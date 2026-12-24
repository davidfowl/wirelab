"""Run the implementation-independent proofs and models, or export the starter kit."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MODULES = ("Chunks", "ChunkSafety", "Writes", "Trailers", "TrailerPairs", "TrailerBody",
           "InterruptedTrailers", "Outstanding", "StreamLength")
TLC = "b6cd3c359d6b9f5ee8af6699fb8e0e87606cbbff644954fbe79fd8f4b68da6f7"


def export(path):
    files = [f"lean/{name}.lean" for name in MODULES]
    files += ["tla/Reuse.tla", "tla/Reuse.cfg"]
    files += ["conformance/" + name for name in
              ("README.md", "Adapter.lean", "cases.json", "run.py", "check.py", "test_runner.py")]
    with zipfile.ZipFile(path, "x") as bundle:
        for name in sorted(files):
            bundle.writestr(zipfile.ZipInfo(name), (ROOT / name).read_bytes())
    print(path, hashlib.sha256(path.read_bytes()).hexdigest())


def proofs(work, adapter):
    def compile_module(name):
        result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"],
                                text=True, cwd=work, env=dict(os.environ, LEAN_PATH=str(work)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout)
        if name == "Check":
            for claim in ("candidateExact", "candidateSegmentation"):
                match = re.search(rf"'{claim}' depends on axioms: \[(.*?)\]", result.stdout, re.S)
                if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
                    raise RuntimeError("Unexpected assumptions for " + claim + "\n" + result.stdout)
        print(result.stdout, end="")

    for name in MODULES:
        shutil.copyfile(ROOT / "lean" / (name + ".lean"), work / (name + ".lean"))
        compile_module(name)
    shutil.copyfile(adapter, work / "Adapter.lean")
    compile_module("Adapter")
    (work / "Check.lean").write_text("""import Adapter

theorem candidateExact (writes : List Nat) (n : Nat) :
    StreamLength.run Candidate.step n writes = some 0 ↔ writes.sum = n :=
  StreamLength.exact Candidate.refines writes n

theorem candidateSegmentation (a b : List Nat) (same : a.sum = b.sum) (n : Nat) :
    StreamLength.run Candidate.step n a = StreamLength.run Candidate.step n b :=
  StreamLength.segmented Candidate.refines a b same n

#print axioms candidateExact
#print axioms candidateSegmentation
""")
    compile_module("Check")


def model(work, jar):
    if hashlib.sha256(jar.read_bytes()).hexdigest() != TLC:
        raise ValueError("unexpected TLC jar")
    shutil.copyfile(ROOT / "tla/Reuse.tla", work / "Reuse.tla")
    cfg = (ROOT / "tla/Reuse.cfg").read_text()
    for fault, prop in (("none", None), ("zero", "Complete"), ("data", "Boundary"), ("close", "Persistence")):
        (work / "Reuse.cfg").write_text(cfg.replace('"none"', f'"{fault}"'))
        result = subprocess.run(["java", "-Xmx192m", "-XX:+UseParallelGC", "-cp", str(jar),
                                 "tlc2.TLC", "-workers", "1", "-seed", "1", "Reuse"],
                                cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
        expected = f"Invariant {prop} is violated" if prop else "No error has been found"
        if (result.returncode == 0) != (prop is None) or expected not in result.stdout:
            raise RuntimeError(result.stdout)
        print(fault, expected)
        print(next(line for line in result.stdout.splitlines() if "distinct states found" in line))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="create a new self-contained source zip")
    parser.add_argument("--lean", action="store_true", help="check portable Lean modules and the sample adapter")
    parser.add_argument("--adapter", type=Path, help="check a local Lean implementation of the adapter contract")
    parser.add_argument("--tlc", type=Path, help="run Reuse and three controls with this tla2tools.jar")
    args = parser.parse_args()
    if not any(vars(args).values()):
        parser.error("select a check or --export")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        if args.lean or args.adapter:
            proofs(work, args.adapter or HERE / "Adapter.lean")
        if args.tlc:
            model(work, args.tlc.resolve())
    if args.export:
        export(args.export)
