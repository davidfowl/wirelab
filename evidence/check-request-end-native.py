"""Check Rattle's reuse clauses and Blood's emitted request close decision."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.blood_grant import compare, definitions
from verification.outbound import translate_clauses


def extract(modules):
    symbol, copies = definitions(modules, "request_close")
    mask, = re.findall(r"xor i1 %r_1, (true|false)", copies[0][0])
    for body in copies:
        compare("request_close", body, {"MASK": mask})
    # The closure passed to the handler has a different return type and
    # shares the prefix. Only the enclosing function returns void.
    callers = [body for text in modules.values() for body in re.findall(
        r"^define \w+ fastcc void @blood\$wire_wire\.handle_input_[a-f0-9]+\$[a-f0-9]+\(.*?^}",
        text, re.M | re.S)]
    call = "call fastcc i1 @blood$wire_wire.request_close$" + symbol + "("
    if not callers or any(body.count(call) != 1 for body in callers):
        raise ValueError("Expected one close decision per emitted request handler")
    print("Checked request close calls in", len(callers), "handlers")
    return mask


def lean(work, name, reject=None):
    result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if reject:
        failed = re.findall(r"'RequestEndNative\.(\w+)' depends on axioms: \[.*?sorryAx", result.stdout)
        if result.returncode != 1 or failed != [reject]:
            raise RuntimeError(result.stdout)
        print("Lean rejected the control at", reject)
    elif result.returncode or "sorryAx" in result.stdout:
        raise RuntimeError(result.stdout)
    else:
        print(result.stdout, end="")


def check(work, ir):
    for name in ("RequestEnd", "RequestEndNative"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), work)
    lean(work, "RequestEnd")
    modules = {file: file.read_text() for file in ir.glob("*.ll")}
    source = (ROOT / "src/rattle/outbound/src/lib.rt").read_text()

    def run(contract, emitted, reject=None):
        raw = work / "outbound.rt"
        raw.write_text(contract)
        inputs = work / "RequestEndInputs.lean"
        translate_clauses(raw, inputs,
                          "pub fn request_close(closing: bool, complete: bool) -> u8",
                          r"(?:closing|complete) ≡ (?:true|false)|result ≡ [01]",
                          "def endSpec (closing complete : Bool) (result : Nat) : Prop :=")
        with inputs.open("a") as output:
            print("def mask : Bool :=", extract(emitted), file=output)
        lean(work, "RequestEndInputs")
        lean(work, "RequestEndNative", reject)

    run(source, modules)
    obligation = "    ensures { closing ≡ false → complete ≡ true → result ≡ 0 }\n"
    run(source.replace(obligation, ""), modules, "rattle")
    altered = dict(modules)
    _, copies = definitions(modules, "request_close")
    for body in copies:
        for path in altered:
            altered[path] = altered[path].replace(body[0], body[0].replace("xor i1 %r_1, true\n", "xor i1 %r_1, false\n"))
    run(source, altered, "bloodExact")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        work = Path(folder)
        ir = work / "ir"
        subprocess.run(["blood", "build", "--emit", "ir", "-o", ir],
                       cwd=ROOT / "tests/library/blood", check=True)
        check(work, ir)
