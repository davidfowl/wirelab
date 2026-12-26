"""Check the three reuse decisions and challenge public client failure observation."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from conformance import handoff, run, window
from verification.switch_path import INSPECT, extract as switch_branch
from verification.client_reuse import blood, cil_caller, cil_handoff
from verification.outbound import csharp, translate_clauses


def compile_module(work, name):
    return subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                          env=dict(os.environ, LEAN_PATH=str(work)), timeout=120,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


def check_contract(work):
    for name in ("Outstanding", "ClientReuse", "ClientBoundary", "ClientWindow", "ClientReuseGate"):
        shutil.copy(root / "lean" / (name + ".lean"), work)
        if name == "ClientReuseGate":
            break
        result = compile_module(work, name)
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout)
    source = (root / "src/rattle/outbound/src/lib.rt").read_text()
    positive = "    ensures { closing ≡ false → buffered ≡ 0 → result ≡ 1 }\n"
    if source.count(positive) != 1:
        raise ValueError("missing positive reuse obligation")
    assembly = root / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
    code = csharp(assembly, "client-reuse")
    print("ClientReuse", code.hex())
    cil_caller(assembly)
    ir = work / "ir"
    subprocess.run(["blood", "build", "--emit", "ir", "-o", ir],
                   cwd=root / "examples/client/blood", check=True, timeout=180)
    modules = {p: p.read_text() for p in ir.glob("*.ll")}

    def verify(cil, modules, reject=None):
        contract = work / "reuse.rt"
        contract.write_text(source.replace(positive, "") if reject == "exact" else source)
        translate_clauses(contract, work / "ReuseClauses.lean",
                          "pub fn client_reuse(closing: bool, buffered: usize) -> u8",
                          r"closing ≡ (?:true|false)|buffered ≡ 0|0 < buffered|result ≡ [0-9]+",
                          "def clientReuseSpec (closing : Bool) (buffered result : Nat) : Prop :=")
        with (work / "ReuseClauses.lean").open("a") as out:
            print(f"def ReuseBytes.cil : List Nat := {list(cil)}", file=out)
            print(f"def ReuseBytes.empty : Nat := {blood(modules)}", file=out)
        result = compile_module(work, "ReuseClauses")
        if result.returncode:
            raise RuntimeError(result.stdout)
        result = compile_module(work, "ClientReuseGate")
        claims = ("exact", "agrees", "nativeAgreement", "cilAgreement", "bloodAgreement")
        if reject:
            broken = re.findall(r"'ClientReuseGate\.(\w+)' depends on axioms: \[.*?sorryAx", result.stdout)
            if result.returncode != 1 or reject not in broken or "unsolved goals" not in result.stdout:
                raise RuntimeError(result.stdout)
            print("Lean rejected the control at", reject)
            return
        if result.returncode:
            raise RuntimeError(result.stdout)
        for claim in claims:
            match = re.search(rf"'ClientReuseGate\.{claim}' depends on axioms: \[(.*?)\]", result.stdout)
            if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
                raise RuntimeError(result.stdout)
        print(result.stdout, end="")

    verify(code, modules)
    verify(code, modules, "exact")
    # Compare against one instead of zero in each compiled representation.
    verify(code[:4] + bytes([0x17]) + code[5:], modules, "cilAgreement")
    changed = {p: text.replace("icmp eq i64 %r_3, 0", "icmp eq i64 %r_3, 1")
               for p, text in modules.items()}
    verify(code, changed, "bloodAgreement")

    # Keep the helper and its contract intact. Substitute zero only at the
    # Blood call site, the same change made in the temporary C# build below.
    call = r"(call fastcc i1 @blood\$wire_wire\.client_reuse\$[a-f0-9]+\(i1 %r_\d+, i64 )%r_\d+\)"
    changed = {p: re.sub(call, r"\g<1>0)", text) for p, text in modules.items()}
    try:
        blood(changed)
    except ValueError as error:
        if str(error) != "unexpected Blood reuse call":
            raise
        print("Blood caller check rejected a discarded buffer count.")
    else:
        raise RuntimeError("Blood caller check missed the dropped count")


def build(work, path):
    subprocess.run(["dotnet", "build", path, "-c", "Release", "--disable-build-servers",
                    "-p:UseSharedCompilation=false"], cwd=work, check=True, timeout=180)


def copy_client(work):
    work.mkdir()
    shutil.copy(root / "global.json", work)
    for path in ("src/csharp", "examples/client/csharp", "tests/library/csharp"):
        shutil.copytree(root / path, work / path, ignore=shutil.ignore_patterns("bin", "obj"))


def check_orderly(command):
    cases = [c for c in json.loads(run.CASES.read_text())["cases"] if c["id"].startswith("eof.")]
    results = list(run.observe("eof", cases, command + ["--eof", "{port}"], 0))
    if len(results) != len(cases) or any(not r["passed"] for r in results):
        raise RuntimeError(results)
    print("Altered reader passed", sum(r["schedules"] for r in results), "EOF schedules.")


def check_dropped_prefix(work):
    copy_client(work)
    reader = work / "src/csharp/SwitchReader.cs"
    text = reader.read_text()
    suffix = "input.AsSpan(pos, end - pos).ToArray()"
    if text.count(suffix) != 1:
        raise RuntimeError("Expected a single buffered handoff")
    reader.write_text(text.replace(suffix, "Array.Empty<byte>()"))
    build(work, "tests/library/csharp")
    output = Path("tests/library/csharp/bin/Release/net11.0")
    snapshots = []
    for project in (root, work):
        assembly = project / output / "Http11.dll"
        switch_branch(assembly, work / "SwitchBytes.lean")
        table = subprocess.check_output(["dotnet", INSPECT, "upgrade-table", assembly])
        snapshots.append((table, (work / "SwitchBytes.lean").read_bytes()))
    if snapshots[0] != snapshots[1]:
        raise RuntimeError("Changed the selection decision while dropping the suffix")
    cil_handoff(root / output / "Http11.dll")
    try:
        cil_handoff(work / output / "Http11.dll")
    except ValueError as error:
        if str(error) != "unexpected CIL handoff copy":
            raise
        print("The copy check rejected the discarded suffix.")
    else:
        raise RuntimeError("CIL check missed the dropped prefix")
    command = ["dotnet", str(work / output / "Checks.dll"), "--handoff"]
    for label in ("tunnel width=2", "switch.discard"):
        [case] = [c for c in handoff.schedules() if c[0] == label]
        try:
            handoff.check(command, [case])
        except ValueError as error:
            missing = case[5] - len(b"HTTP/1.1 200 OK\r\n\r\n")
            expected = f"{label}: expected {len(case[6])} opaque bytes, got {case[6][missing:].hex() or '-'}"
            if str(error) != expected:
                raise
            print("Unchanged Upgrade decision. The controlled reader caught lost data.", error)
        else:
            raise RuntimeError("Observer missed the discarded prefix")


def check_read_error(work):
    # A transport failure must never supply the delimiter of a body.
    copy_client(work)
    source = work / "src/csharp/Server.cs"
    original = source.read_text()
    read = "end = await transport.ReadAsync(ReadWindow, token);"
    if original.count(read) != 1:
        raise ValueError("missing close-delimited read")
    source.write_text(original.replace(read, "try { " + read + " } catch (IOException) { end = 0; }"))
    build(work, "tests/library/csharp")
    command = ["dotnet", str(work / "tests/library/csharp/bin/Release/net11.0/Checks.dll")]
    check_orderly(command)
    window.check(command + ["--window"])
    try:
        window.check(command + ["--window"], terminal=True)
    except ValueError as error:
        expected = ("eof.until-close cut=19 end=error width=1: "
                    "expected 'failed - 19 refused error', got '200 - 19 refused error'")
        if str(error) != expected:
            raise
        print("Controlled failure caught publication after an I/O error.", error)
    else:
        raise RuntimeError("a transport error supplied an orderly EOF")


def check_lost_byte(work):
    copy_client(work)
    source = work / "src/csharp/ClientWire.cs"
    original = source.read_text()
    call = "ClientReuse(close, end - pos)"
    if original.count(call) != 1:
        raise ValueError("missing reuse call")
    source.write_text(original.replace(call, "ClientReuse(close, 0)"))
    build(work, "tests/library/csharp")
    folder = work / "tests/library/csharp/bin/Release/net11.0"
    assembly = folder / "Http11.dll"
    actual = root / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
    if csharp(assembly, "client-reuse") != csharp(actual, "client-reuse"):
        raise RuntimeError("the decision itself changed")
    try:
        cil_caller(assembly)
    except ValueError as error:
        if str(error) != "unexpected CIL reuse call":
            raise
    else:
        raise RuntimeError("caller check missed the dropped count")
    command = ["dotnet", str(folder / "Checks.dll")]
    check_orderly(command)
    try:
        window.check(command + ["--window"])
    except ValueError as error:
        expected = "eof.fixed extra=1 width=4: expected '200 6100ff62 43 refused', got '200 6100ff62 43 ready'"
        if str(error) != expected:
            raise
        print("Controlled reads caught the false ready result.", error)
    else:
        raise RuntimeError("controlled reads missed the dropped count")


def check_late_send(work):
    copy_client(work)
    source = work / "src/csharp/ClientConnection.cs"
    original = source.read_text()
    if original.count("reusable = false;") != 1:
        raise ValueError("expected a single retirement guard")
    # The look at the socket before reuse (#185) would stop this send as well.
    # Take it out here, so that this check still measures the guard alone.
    if original.count("            CheckUnread();\n") != 1:
        raise ValueError("expected a single look at the socket")
    source.write_text(original.replace("reusable = false;", "reusable = true;").replace("            CheckUnread();\n", ""))
    for path in ("examples/client/csharp", "tests/library/csharp"):
        build(work, path)
    cases = {c["id"]: c for c in json.loads(run.CASES.read_text())["cases"]}
    example = work / "examples/client/csharp/bin/Release/net11.0/ClientExample.dll"
    checks = work / "tests/library/csharp/bin/Release/net11.0/Checks.dll"
    [old] = run.observe("client", [cases["client.short-fixed"]], ["dotnet", str(example), "{port}"], 0)
    if not old["passed"]:
        raise RuntimeError(old)
    # Feed the same bytes as client.short-fixed to the public two-call probe.
    data = cases["client.short-fixed"]["responses"][0]
    case = dict(cases["eof.fixed"], head=data[:-2], encoded="abc", decoded="abc", cut=len(data))
    [new] = run.observe("eof", [case], ["dotnet", str(checks), "--eof", "{port}"], 0)
    length = len(run.wire(case["head"] + case["encoded"]))
    expected = f"whole cut {len(data)}/{length}: unexpected request after final input expected b'', got b'G'"
    if new["passed"] or new["error"] != expected:
        raise RuntimeError(new)
    print("The short-body check passed. After EOF the altered connection sent a second GET.")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check_contract(Path(temp))
        check_dropped_prefix(Path(temp) / "handoff")
        check_read_error(Path(temp) / "error")
        check_lost_byte(Path(temp) / "lost")
        check_late_send(Path(temp) / "late")
