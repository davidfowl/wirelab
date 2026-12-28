"""Extract quota instructions and audit the counter passed between runtime-async methods."""
import json
import os
from pathlib import Path
from shutil import copy
import subprocess
import sys
from tempfile import TemporaryDirectory

from verification import request_line
from verification.body import Body
from ...first_fill.writer.reconnect.frames.scratch.native.run import artifacts

HERE = Path(__file__).parent


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inspector(work):
    tool = work / "inspect"
    tool.mkdir()
    for name in ("Program.cs", "Inspect.csproj", "BufferedLine.cs"):
        copy(Path("verification/inspect") / name, tool)
    path = tool / "Program.cs"
    source = path.read_text()
    marker = 'static bool IsAsyncSelector(string name) => name is'
    require(source.count(marker) == 1, "review inspector")
    path.write_text(source.replace(marker, """if (args is ["quota-step", var dll])
{
    var quota = Assembly.LoadFile(Path.GetFullPath(dll)).GetType("Quota", true)!;
    foreach (var name in new[] { "Admit", "AllowReuse", "Debit" })
    {
        var member = quota.GetMethod(name, BindingFlags.Public | BindingFlags.Static)!;
        var quotaBody = member.GetMethodBody()!;
        if (quotaBody.ExceptionHandlingClauses.Count != 0 || member.IsGenericMethod ||
            member.ReturnType != (name == "Debit" ? typeof(uint) : typeof(bool)) ||
            !member.GetParameters().Select(p => p.ParameterType).SequenceEqual(new[] { typeof(uint) }))
            throw new InvalidDataException(name);
        Console.WriteLine(name + " " + Convert.ToHexString(quotaBody.GetILAsByteArray()!));
    }
    return;
}
""" + marker + ' "ExchangeStep" or'))
    subprocess.run(["dotnet", "build", tool, "-c", "Release", "--disable-build-servers", "-v:q",
                    "-o", work / "tools"], check=True)
    return work / "tools/Inspect.dll"


def quota(tool, library):
    rows = subprocess.check_output(["dotnet", tool, "quota-step", library], text=True).splitlines()
    definitions = []
    for name, row in zip(("Admit", "AllowReuse", "Debit"), rows, strict=True):
        key, code = row.split()
        require(key == name, "wrong quota method")
        definitions.append(f"def {name} : List Nat := {list(bytes.fromhex(code))}")
    return "namespace QuotaBytes\n" + "\n".join(definitions) + "\nend QuotaBytes\n"


def targets(method, i):
    return [method.by_pc[t] for t in method.rows[i]["targets"]]


def check(loop, step):
    require(len(loop.rows) == 105 and len(step.rows) == 1000, "review compiler output")
    used = "System.UInt32 used"
    out = "System.UInt32 #44"
    require(loop.writes(used) == [1, 40] and step.writes(used) == [153], "counter writes")
    loop.match(0, """ldc 0
        stloc System.UInt32 used
        br""")
    loop.match(28, """ldarg this
        call Wire::System.Threading.Tasks.ValueTask Fill()
        await System.Threading.Tasks.ValueTask
        ldc 1
        stloc System.Boolean entered
        ldarg this
        ldarg System.Threading.CancellationTokenSource timeout
        ldarg System.Func`1[ServerApplication] createApplication
        ldloc System.UInt32 used
        ldloc System.Threading.CancellationTokenRegistration pendingHead
        call Wire::System.Threading.Tasks.ValueTask`1[System.UInt32] ExchangeStep(System.Threading.CancellationTokenSource, System.Func`1[ServerApplication], UInt32, System.Threading.CancellationTokenRegistration)
        await System.Threading.Tasks.ValueTask`1[System.UInt32]
        stloc System.UInt32 used
        ldloc System.UInt32 used
        brtrue.s
        leave
        leave.s""")
    loop.match(97, """ldarg this
        ldflda Wire::System.Threading.CancellationToken draining
        call System.Threading.CancellationToken::Boolean get_IsCancellationRequested()
        brtrue.s
        ldloc System.UInt32 used
        call Quota::Boolean Admit(UInt32)
        brtrue""")
    loop.match(104, "ret")
    require(all(targets(loop, i) == [j] for i, j in
                [(2, 97), (42, 44), (43, 104), (44, 50), (50, 81), (83, 97), (100, 104), (103, 3)]),
            "loop branches")
    loop.match(7, "ldc 0\nstloc System.Int32 #3")
    loop.match(50, "leave.s")
    loop.match(81, "ldloc System.Int32 #3\nldc 1\nbne.un.s")
    require(loop.writes("System.Int32 #3") == [8, 79], "loop handler flag")
    step.match(100, "ldarg System.UInt32 used\ncall Quota::Boolean AllowReuse(UInt32)")
    step.match(151, "ldarg System.UInt32 used\ncall Quota::UInt32 Debit(UInt32)\nstarg.s System.UInt32 used")
    require(step.only("Quota::UInt32 Debit(UInt32)") == 152, "single debit site")
    stores = [52, 508, 919, 925, 928, 984]
    require(step.writes(out) == stores and
            [i for i, r in enumerate(step.rows) if r["name"] == "ret"] == [999], "return variable")
    for i in stores:
        value = "ldarg System.UInt32 used" if i == 928 else "ldc 0"
        step.match(i-1, value + "\nstloc " + out + ("\nleave.s" if i == 984 else "\nleave"))
        require(targets(step, i+1) == [998], "return target")
    step.match(998, "ldloc " + out + "\nret")
    # Every normal return must use one of the checked stores. Each
    # three-instruction block above rejects entry past its value load.
    entries = [i for i in range(len(step.rows)) if 998 in targets(step, i)]
    require(entries == [i + 1 for i in stores] and step.rows[998]["start"] not in step.roots and
            step.rows[997]["flow"] == "Throw", "unchecked result path")
    # Follow ordinary branches with all conditions nondeterministic. Treat
    # leave as reaching its target if cleanup succeeds. Check handlers as
    # independent roots too. Never infer equivalence of exception behavior.
    pending = [(step.by_pc[pc], 0) for pc in step.roots]
    seen = set()
    while pending:
        i, debits = pending.pop()
        if (i, debits) in seen:
            continue
        seen.add((i, debits))
        debits += i == 153
        require(debits <= 1, "repeated debit")
        if i == 928:
            require(debits == 1, "resume without debit")
        flow = step.rows[i]["flow"]
        edges = targets(step, i)
        if flow in ("Call", "Next", "Meta", "Cond_Branch"):
            edges.append(i+1)
        else:
            require(flow in ("Branch", "Throw", "Return"), "unknown flow")
        pending.extend((j, debits) for j in edges)
    require((928, 1) in seen, "unreachable resume")


def prove(root, work):
    tool = inspector(work)
    stock, step = (root / arm / "jit/Http11.dll" for arm in ("stock", "scratch"))
    data = quota(tool, step)
    require(data == quota(tool, stock), "different quotas")
    loop, inner = Body(step, inspect=tool), Body(step, "ExchangeStep", inspect=tool)
    check(loop, inner)
    parser = Body(step, "ParseRequestLine", inspect=tool).data
    request_line.check_caller(Body(stock, "ParseRequestLine", inspect=tool).data,
                              Body(stock, inspect=tool))
    request_line.check_caller(parser, inner)
    try:
        request_line.check_caller(parser, loop)
    except ValueError as error:
        require("expected one" in str(error) and "found 0" in str(error), "unexpected caller failure")
        print("The shipping Session caller check rejects the split. Both actual parser callers matched.")
    else:
        raise ValueError("review the shipping caller")
    (work / "QuotaBytes.lean").write_text(data)
    for name in ("Policy", "Cycle", "QuotaBytes", "Quota", "Step"):
        if name != "QuotaBytes":
            copy((HERE if name == "Step" else Path("lean")) / (name + ".lean"), work)
        subprocess.run(["lean", "-DwarningAsError=true", "-o", name + ".olean", name + ".lean"],
                       cwd=work, env=dict(os.environ, LEAN_PATH=str(work)), check=True, timeout=90)


def replay(root):
    before = artifacts(root)
    with (root / "trials.jsonl").open() as log:
        require(json.loads(next(log)) == before, "capture mismatch")
    with TemporaryDirectory() as tmp:
        prove(root, Path(tmp))
    require(before == artifacts(root), "binaries changed")


if __name__ == "__main__":
    replay(Path(sys.argv[1]).resolve())
