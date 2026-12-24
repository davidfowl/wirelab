"""Translate the native shutdown postconditions and challenge them with a missing clause."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from verification.outbound import translate_clauses


def compile_module(work, module):
    run = subprocess.run(["lean", "-o", module + ".olean", module + ".lean"],
                         env=dict(os.environ, LEAN_PATH=str(work)), cwd=work, timeout=60,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return run


with tempfile.TemporaryDirectory() as directory:
    work = Path(directory)
    for module in ("Shutdown", "ShutdownDecision"):
        shutil.copy(root / "lean" / (module + ".lean"), work)
    run = compile_module(work, "Shutdown")
    if run.returncode:
        raise RuntimeError(run.stdout)
    source = (root / "src/rattle/outbound/src/lib.rt").read_text()
    keep = "    ensures { expired ≡ false → active ≡ true → result ≡ 1 }\n"
    if source.count(keep) != 1:
        raise ValueError("expected one obligation for preserving active exchanges")
    for weakened in (False, True):
        spec = work / "contract.rt"
        spec.write_text(source.replace(keep, "") if weakened else source)
        translate_clauses(spec, work / "ShutdownAction.lean",
                          "pub fn shutdown_action(active: bool, expired: bool) -> u8",
                          r"(?:active|expired) ≡ (?:true|false)|result ≡ [0-9]+",
                          "def shutdownSpec (active expired : Bool) (result : Nat) : Prop :=")
        run = compile_module(work, "ShutdownAction")
        if run.returncode:
            raise RuntimeError(run.stdout)
        run = compile_module(work, "ShutdownDecision")
        if weakened:
            if (run.returncode != 1 or "unsolved goals" not in run.stdout
                    or "case true.false" not in run.stdout or "result = 1" not in run.stdout):
                raise RuntimeError(run.stdout)
            print("Lean rejected the missing preserve clause for active=true, expired=false.")
        else:
            if run.returncode:
                raise RuntimeError(run.stdout)
            for theorem in ("actions", "preserves"):
                match = re.search(rf"'ShutdownDecision.{theorem}' depends on axioms: \[(.*?)\]", run.stdout)
                if not match or set(match[1].split(", ")) - {"propext", "Classical.choice", "Quot.sound"}:
                    raise RuntimeError(run.stdout)
            print(run.stdout, end="")
