"""Recheck warm lease ownership and a single idle cancellation with pinned TLC."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from bench.deployment.run import digest
from .build import HERE

EXPECTED = {
    "none": "No error has been found",
    "retain": "Invariant Returned is violated",
    "drop": "Temporal properties were violated",
    "forget": "Invariant Handoff is violated",
    "skip": "Temporal properties were violated",
}


def check(jar):
    if digest(jar) != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
        raise ValueError("expected TLC 2.19")
    for fault, message in EXPECTED.items():
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            shutil.copy(HERE / "Late.tla", folder)
            shutil.copy(HERE.parent / "receive/model/Receive.tla", folder)
            (folder / "Late.cfg").write_text(f"""SPECIFICATION LateSpec
CONSTANT Fault = "{fault}"
INVARIANTS Returned Owned Handoff NoLease
PROPERTIES Queued Retires
""")
            run = subprocess.run(["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                                  "-cp", jar, "tlc2.TLC", "-workers", "1", "-fp", "0", "-seed", "1", "Late"],
                                 cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
            print(fault, run.stdout)
            if (run.returncode == 0) != (fault == "none") or message not in run.stdout:
                raise ValueError(f"unexpected TLC outcome for {fault}")
            if fault in ("drop", "skip"):
                # Require the expected stalled state and pending input.
                states = re.findall(r'pc = "(\w+)"', run.stdout)
                data = re.findall(r'data = "(\w+)"', run.stdout)
                final = "sleep" if fault == "drop" else "closed"
                if states[-1] != final or data[-1] == "absent" or "Stuttering" not in run.stdout:
                    raise ValueError(f"wrong counterexample for {fault}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path)
    check(parser.parse_args().jar.resolve())
