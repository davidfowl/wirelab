"""Check parked upload ownership in both completion orders."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(first, fault="none", claim="", *witness):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Parked.tla"), work)
        Path(work, "Parked.cfg").write_text(f"""SPECIFICATION Spec
CONSTANTS First = {first} Fault = "{fault}"
INVARIANTS OneWorker {claim or "Ledger Refusal Admitted Once"}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Parked"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    marker = f"Invariant {claim} is violated" if claim else "No error has been found"
    last = output.rsplit("State ", 1)[-1]
    if (bool(run.returncode) != bool(claim) or marker not in output
            or not all(item in last for item in witness)):
        raise ValueError(output[-3000:])
    count = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print(first, fault, marker, witness or count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check(1)
    check(2)
    check(1, "park", "Refusal", "probe = 100")
    check(2, "debit", "Admitted", '"refused"', "free = 0")
    check(1, "repeat", "Once", "grants = <<2, 1>>")
    check(1, "omit", "Ledger", 'phase = <<"done", "parked">>', "free = 0")
    check(2, "twice", "Ledger", "refunds = <<0, 2>>", "free = 8388608")
