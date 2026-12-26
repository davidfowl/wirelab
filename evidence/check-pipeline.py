"""Check the final-response decision against native clauses, Blood IR and Release CIL."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conformance import pipeline, pipeline_handoff
from verification.blood_grant import compare, definitions
from verification.pipeline_caller import blood_caller, cil_caller
from verification.outbound import csharp, translate_clauses


PIPELINE = re.compile(
    r"^define \w+ fastcc void @blood\$wire_wire\.ClientConnection\.pipeline_[a-f0-9]+\$[a-f0-9]+\(.*?^}",
    re.M | re.S)


def change_queue(match):
    # Change the actual second operand in each checked caller. Register numbers
    # shift when the compiler changes unrelated code earlier in the loop.
    body = match[0]
    more, = re.findall(r"call fastcc i8 @blood\$wire_wire\.pipeline_action\$[a-f0-9]+\(i1 %r_\d+, i1 (%r_\d+),", body)
    comparison = f"  {more} = icmp ult i64 "
    if body.count(comparison) != 1:
        raise ValueError("Expected one queue comparison in the Blood caller")
    return body.replace(comparison, f"  {more} = icmp ule i64 ")


def blood(modules):
    symbol, copies = definitions(modules, "pipeline_action")
    values = {}
    for name, slot in [("ADVANCE", 3), ("SHORT", 2), ("IDLE", 13), ("RETIRE", 12)]:
        value, = re.findall(rf"%r_{slot} = select i1 true, i8 ([0-3]), i8 \1\n", copies[0][0])
        values[name] = int(value)
    for body in copies:
        # Extra transport instantiations may add an inline copy with
        # an optimizer hint. Compare every instruction in every copy.
        hint = " inlinehint" if (body[1] == "available_externally" and
                                 body[0].partition("\n")[0].endswith(" inlinehint #0 {")) else ""
        compare("pipeline_action", body, dict(values, HINT=hint))
    callers = [body for text in modules.values() for body in PIPELINE.findall(text)]
    call = "call fastcc i8 @blood$wire_wire.pipeline_action$" + symbol + "("
    if not callers or any(body.count(call) != 1 for body in callers):
        raise ValueError("Expected one decision per emitted pipeline")
    for body in callers:
        blood_caller(body, symbol)
    return ("if more then (if closing then {SHORT} else {ADVANCE}) "
            "else if closing || buffered then {RETIRE} else {IDLE}").format(**values)


def cil(code):
    # ldarg.1, brfalse.s +7, ldarg.0, brtrue.s +2, two constant returns,
    # ldarg.0, ldarg.2, or, brtrue.s +2, two constant returns.
    match = re.fullmatch("032c07022d02(1[6-9])2a(1[6-9])2a0204602d02(1[6-9])2a(1[6-9])2a", code.hex())
    if not match:
        raise ValueError(f"Unrecognized PipelineAction {code.hex()}")
    advance, short, idle, retire = [int(op, 16) - 0x16 for op in match.groups()]
    return (f"if more then (if closing then {short} else {advance}) "
            f"else if closing || buffered then {retire} else {idle}")


def compile_lean(work, name, reject=None):
    result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if reject:
        failed = re.findall(r"'ClientPipelineNative\.(\w+)' depends on axioms: \[.*?sorryAx", result.stdout)
        if result.returncode != 1 or failed != [reject]:
            raise RuntimeError(result.stdout)
        print("Lean rejected the control at", reject)
    elif result.returncode or "sorryAx" in result.stdout:
        raise RuntimeError(result.stdout)
    else:
        print(result.stdout, end="")


def check(work):
    for name in ("Outstanding", "ClientPipeline", "ClientPipelineNative"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), work)
    compile_lean(work, "Outstanding")
    compile_lean(work, "ClientPipeline")
    source = (ROOT / "src/rattle/outbound/src/lib.rt").read_text()
    assembly = ROOT / "tests/library/csharp/bin/Release/net11.0/Http11.dll"
    cil_caller(assembly)
    code = csharp(assembly, "pipeline-action")
    print("Release CIL", code.hex())
    ir = work / "ir"
    subprocess.run(["blood", "build", "--emit", "ir", "-o", ir],
                   cwd=ROOT / "tests/library/blood", check=True, timeout=240)
    modules = {p: p.read_text() for p in ir.glob("*.ll")}

    def run(contract, emitted, data, reject=None):
        raw = work / "outbound.rt"
        raw.write_text(contract)
        inputs = work / "PipelineInputs.lean"
        translate_clauses(raw, inputs,
                          "pub fn pipeline_action(closing: bool, more: bool, buffered: bool) -> u8",
                          r"(?:closing|more|buffered) ≡ (?:true|false)|result ≡ [0-3]",
                          "def pipelineSpec (closing more buffered : Bool) (result : Nat) : Prop :=")
        with inputs.open("a") as output:
            for label, expression in [("blood", blood(emitted)), ("cil", cil(data))]:
                print(f"def {label}Action (closing more buffered : Bool) : Nat := {expression}", file=output)
        compile_lean(work, "PipelineInputs")
        compile_lean(work, "ClientPipelineNative", reject)

    run(source, modules, code)
    wrong_queue = {path: PIPELINE.sub(change_queue, text) for path, text in modules.items()}
    try:
        blood(wrong_queue)
    except ValueError as error:
        if str(error) != "unexpected Blood pipeline call":
            raise
        print("Blood IR caller check rejected <= in place of <.")
    else:
        raise RuntimeError("Blood caller check missed the extra request")
    advance = "    ensures { more ≡ true → closing ≡ false → result ≡ 2 }\n"
    run(source.replace(advance, ""), modules, code, "rattle")
    # Change the advance result to retire. Preserve the checked instruction shape.
    run(source, modules, code[:6] + b"\x16" + code[7:], "cil")
    changed = dict(modules)
    _, copies = definitions(modules, "pipeline_action")
    for body in copies:
        for path in changed:
            changed[path] = changed[path].replace(body[0], body[0].replace("i8 2, i8 2", "i8 0, i8 0"))
    run(source, changed, code, "blood")


def changed_caller(work, replacement):
    # A correct compiled helper can still receive the wrong queue length.
    shutil.copy(ROOT / "global.json", work)
    for path in ("src/csharp", "tests/library/csharp"):
        shutil.copytree(ROOT / path, work / path, ignore=shutil.ignore_patterns("bin", "obj"))
    source = work / "src/csharp/ClientPipeline.cs"
    text = source.read_text()
    call = "PipelineAction(close, i + 1 < methods.Length, pos != end)"
    if text.count(call) != 1:
        raise ValueError("Missing pipeline caller")
    source.write_text(text.replace(call, replacement))
    subprocess.run(["dotnet", "build", "tests/library/csharp", "-c", "Release",
                    "--disable-build-servers", "-p:UseSharedCompilation=false"],
                   cwd=work, check=True, timeout=240)
    folder = Path("tests/library/csharp/bin/Release/net11.0")
    if csharp(work / folder / "Http11.dll", "pipeline-action") != csharp(ROOT / folder / "Http11.dll", "pipeline-action"):
        raise ValueError("Caller mutation changed the decision")
    try:
        cil_caller(work / folder / "Http11.dll")
    except ValueError as error:
        if str(error) != "unexpected CIL pipeline call":
            raise
        print("CIL caller check rejected", replacement)
    else:
        raise RuntimeError("CIL caller check missed the changed arguments")
    return ["dotnet", str(work / folder / "Checks.dll")]


def lost_queue(work):
    command = changed_caller(work, "PipelineAction(close, false, pos != end)")
    first, = [case for case in pipeline.schedules() if case.name == "close-first"]
    try:
        pipeline.observe([*command, "--pipeline"], first, False)
    except ValueError as error:
        wrong = pipeline.LAST + b"end 1 0\n"
        if str(error) != f"exit 0, expected {first.output!r}, got {wrong!r}":
            raise
        print("Unchanged CIL decision. TCP observer rejected false batch success.", error)
    else:
        raise RuntimeError("Observer missed the lost queue")


def lost_surplus(work):
    command = changed_caller(work, "PipelineAction(close, i + 1 < methods.Length, false)")
    print("Changed caller passed", pipeline.check([*command, "--pipeline"]), "ordinary pipeline schedules.")
    for method in ("connect", "upgrade"):
        case = next(c for c in pipeline_handoff.schedules() if c.name == "surplus" and c.method == method)
        row = f"batch-{method} {case.width} {case.data.hex()}\n"
        line = subprocess.check_output([*command, "--handoff"], input=row, text=True, timeout=15)
        count, ok, ready, _, _, _, sent = line.split()
        if (count, ok, ready) != ("2", "1", "1") or not bytes.fromhex(sent).startswith(
                pipeline_handoff.REQUESTS + (b"CONNECT " if method == "connect" else b"GET /chat ")):
            raise RuntimeError("Expected an extra switch request after one surplus byte")
        try:
            pipeline_handoff.observe(case, line)
        except ValueError as error:
            print("Observer rejected", method, "after one surplus byte.", error)
        else:
            raise RuntimeError("Observer missed the extra switch request")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
    with TemporaryDirectory() as folder:
        lost_queue(Path(folder))
    with TemporaryDirectory() as folder:
        lost_surplus(Path(folder))
