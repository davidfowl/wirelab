"""Run #199's two listener outcomes and require two distinct failures."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[2] / "scratch/tla2tools.jar")).resolve()
DIGEST = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(name, standby, blocked=False, preserve=True, failure=None):
    config = f"""SPECIFICATION Spec
CONSTANTS Standby = {str(standby).upper()} BlockTransfer = {str(blocked).upper()}
INVARIANTS OneSlot Outcome {"Preserved" if preserve else ""}
PROPERTY Progress
"""
    with TemporaryDirectory() as tmp:
        shutil.copy(HERE / "ActivationLoss.tla", tmp)
        Path(tmp, "ActivationLoss.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={tmp}", "-Xmx192m", "-XX:+UseSerialGC", "-XX:TieredStopAtLevel=1",
             "-cp", str(JAR), "tlc2.TLC", "-workers", "1", "ActivationLoss"],
            cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    log = result.stdout
    expected = failure or "No error has been found"
    if expected not in log or (result.returncode == 0) != (failure is None):
        raise RuntimeError(f"{name}\n{log}")
    if failure:
        # A crash before A's reply, or a failed fresh GET, would be a
        # different counterexample. Check each original peer separately.
        final = log.rsplit("State ", 1)[-1]
        route, old, fresh = ("pending", "queued", "absent") if blocked else ("rebound", "reset", "B")
        witness = ['post = "replied"', "exited = TRUE", f'route = "{route}"',
                   f'early |-> "{old}"', f'gap |-> "{old}"', f'fresh |-> "{fresh}"',
                   'refs = {"standby"}' if blocked else 'refs = {}']
        if not all(item in final for item in witness):
            raise RuntimeError(f"{name}: wrong final state\n{final}")
        print(f"{route}: early={old}, gap={old}, fresh={fresh}", flush=True)
    stats = next(line for line in log.splitlines() if line[:1].isdigit() and "distinct states found" in line)
    print(f"{name}: {expected}. {stats}", flush=True)


if __name__ == "__main__":
    if sha256(JAR.read_bytes()).hexdigest() != DIGEST:
        raise RuntimeError("unexpected TLC jar")
    check("standby", True)
    check("rebind", False, preserve=False)
    check("rebind cannot preserve", False, failure="Invariant Preserved is violated")
    check("no transfer", True, blocked=True, failure="Deadlock reached")
