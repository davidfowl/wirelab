"""Check pipe occupancy and require witnesses for both empty-snapshot orders."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ....model.check import JAR, PIN


def check(fault="none", claim="Queued", *witness):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Snapshot.tla"), work)
        Path(work, "Snapshot.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANT {claim}
PROPERTY Progress
''')
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-fp", "0", "Snapshot"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if not witness:
        if run.returncode or "No error has been found" not in output:
            raise RuntimeError(output[-3000:])
        print(next(s for s in reversed(output.splitlines()) if "distinct states found" in s))
        return
    last = output.rsplit("State ", 1)[-1]
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    order = [a for a in actions if a in ("Sample", "Steal", "Observe")]
    expected = ["Sample", "Steal", "Observe"] if fault == "other" else ["Sample", "Observe"]
    if (not run.returncode or f"Invariant {claim} is violated" not in output
            or order != expected or any(field not in last for field in witness)):
        raise RuntimeError(output[-3000:])
    split = actions.index("Sample")
    print(fault, claim, "rejected", actions[:split].count("Emit"), "bytes before sample,",
          actions[split:].count("Emit"), "after", order)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    check("none", "NoEmptyTwo", "count = 0", "first = 2", "written = TRUE")
    check("none", "NoEmptyThree", "count = 0", "first = 3", "written = TRUE")
    check("omitLF", "Queued", "count = 9", "first = 2", "whole = <<>>")
    check("other", "Queued", "stolen = TRUE", "first = 2", "written = TRUE")
