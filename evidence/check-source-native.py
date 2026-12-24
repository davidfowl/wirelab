"""Check Rattle's source clauses and Blood's pre-optimization read window."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from verification.blood_grant import compare, definitions, number
from verification.outbound import translate_clauses


def extract(modules):
    symbol, copies = definitions(modules, "source_window")
    probe = number(copies[0], r"ret i64 (\d+)")
    for body in copies:
        compare("source_window", body, {"PROBE": probe})
    pumps = [body for text in modules.values() for body in re.findall(
        r"^define [^\n]*@blood\$wire_wire\.source_pump_[a-f0-9]+\$[^\n]*\n.*?^}", text, re.M | re.S)]
    call = f"call fastcc i64 @blood$wire_wire.source_window${symbol}("
    if not pumps or any(body.count(call) != 1 for body in pumps):
        raise ValueError("Expected one source decision in each emitted pump")
    return probe


def lean(work, name, reject=None):
    result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=work,
                            env=dict(os.environ, LEAN_PATH=str(work)), text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    if reject:
        failed = re.findall(r"'SourceReadNative\.(\w+)' depends on axioms: \[.*?sorryAx", result.stdout)
        expected = [reject] if reject == "rattle" else ["bloodExact", "bloodCursor"]
        if result.returncode != 1 or failed != expected:
            raise RuntimeError(result.stdout)
        print("Lean rejected the control at", reject)
    elif result.returncode or "sorryAx" in result.stdout:
        raise RuntimeError(result.stdout)
    else:
        print(result.stdout, end="")


def check(work, ir):
    for name in ("SourceRead", "SourceReadNative"):
        shutil.copy(ROOT / "lean" / (name + ".lean"), work)
    lean(work, "SourceRead")
    modules = {file: file.read_text() for file in ir.glob("*.ll")}
    source = (ROOT / "src/rattle/outbound/src/lib.rt").read_text()

    def run(contract, emitted, reject=None):
        raw = work / "outbound.rt"
        raw.write_text(contract)
        inputs = work / "SourceReadInputs.lean"
        term = r"(?:left|cap|result|[01])"
        translate_clauses(raw, inputs,
                          "pub fn source_window(chunked: bool, left: usize, cap: usize) -> usize",
                          rf"chunked ≡ (?:true|false)|{term} (?:≡|≤|<) {term}",
                          "def sourceSpec (chunked : Bool) (left cap result : Nat) : Prop :=")
        with inputs.open("a") as output:
            print("def bloodProbe : Nat :=", extract(emitted), file=output)
        lean(work, "SourceReadInputs")
        lean(work, "SourceReadNative", reject)

    run(source, modules)
    obligation = "    ensures { left ≡ 0 → chunked ≡ true → result ≡ 1 }\n"
    run(source.replace(obligation, ""), modules, "rattle")
    altered = dict(modules)
    _, copies = definitions(modules, "source_window")
    for body in copies:
        for path in altered:
            altered[path] = altered[path].replace(body[0], body[0].replace("ret i64 1\n", "ret i64 2\n"))
    run(source, altered, "bloodExact")


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        work = Path(folder)
        ir = work / "ir"
        subprocess.run(["blood", "build", "--emit", "ir", "-o", ir],
                       cwd=ROOT / "tests/library/blood", check=True)
        check(work, ir)
