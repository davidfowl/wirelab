"""Require the refund counts, cleanup ownership and five counterexamples."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(mode, full=True, violation="", *witness, invariants="PerWave NoNewCharge LastOnly"):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("FinalRefund.tla"), work)
        Path(work, "FinalRefund.cfg").write_text(f"""SPECIFICATION Spec
CONSTANTS Full = {str(full).upper()} Mode = "{mode}"
INVARIANTS Ledger {violation or invariants}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "FinalRefund"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if violation:
        last = output.rsplit("State ", 1)[-1]
        if (not run.returncode or f"Invariant {violation} is violated" not in output
                or not all(term in last for term in witness)):
            raise ValueError(output[-3000:])
        result = " -> ".join(re.findall(r"^State \d+: <(\w+) ", output, re.M)[1:])
    elif run.returncode or "No error has been found" not in output:
        raise ValueError(output[-3000:])
    else:
        result = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print(mode, "full" if full else "tiny", result, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("atomic")
    check("atomic", False)
    check("disabled")
    # Counts alone accept a call by the first worker to refund.
    check("first", invariants="PerWave")
    check("first", True, "LastOnly", "calls = <<1, 0>>", "wrongOwner = TRUE")
    check("load", True, "PerWave", "calls = <<2, 0>>")
    check("charge", False, "PerWave", "calls = <<1, 0>>")
    check("early", True, "PerWave", "calls = <<2, 0>>", "prior = <<1, 1>>")
    check("overlap", True, "NoNewCharge", "busyAtCall = TRUE", "free = 1")
