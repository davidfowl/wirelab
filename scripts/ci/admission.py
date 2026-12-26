"""Fast, offline subset of conformance.check for byte accounting and admission."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from conformance import check


def lean(work):
    # BodyBudget imports StreamLength. Build both in isolation so a stale
    # object from a previous run cannot stand in for the checked source.
    for name in ("StreamLength", "BodyBudget"):
        source = name + ".lean"
        shutil.copyfile(check.ROOT / "lean" / source, work / source)
        result = subprocess.run(
            ["lean", "-DwarningAsError=true", "-o", name + ".olean", source],
            cwd=work, env=dict(os.environ, LEAN_PATH=str(work)), timeout=240,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode or "sorryAx" in result.stdout:
            raise RuntimeError(result.stdout)
        print(result.stdout, end="")
    check.check_lifetime(work)


def tlc(work):
    jar = Path(os.environ.get("TLC_JAR", check.ROOT.parent / "scratch/tla2tools.jar")).resolve()
    if hashlib.sha256(jar.read_bytes()).hexdigest() != check.TLC:
        raise ValueError("unexpected TLC jar")
    check.check_model(work, jar, "Admission", {"race": "Bound", "early": "Accounting", "leak": "Accounting"})
    # A lost refund stays within capacity, so Bound alone misses it.
    check.check_model(work, jar, "Admission", {"leak": None}, omit="Accounting")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("lean", "tlc"))
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        (lean if args.mode == "lean" else tlc)(Path(folder))
