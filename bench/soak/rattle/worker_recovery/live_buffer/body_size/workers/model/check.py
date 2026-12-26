"""Check stable ownership and require contrasting quiet samples."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ....model.check import JAR, PIN


def check(claim="", miscount=False, weak=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Visits.tla"), work)
        Path(work, "Visits.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Miscount = {str(miscount).upper()}
INVARIANTS Totals Owners {"" if weak else "Pairs"} {claim}
PROPERTY Progress
''')
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Visits"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = result.stdout
    violation = "Pairs" if miscount and not weak else claim
    if not violation:
        if result.returncode or "No error has been found" not in output:
            raise RuntimeError(output[-3000:])
        print(f"{miscount=} {weak=}", next(s for s in reversed(output.splitlines()) if "distinct states found" in s))
        return
    last = output.rsplit("State ", 1)[-1]
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    if (not result.returncode or f"Invariant {violation} is violated" not in output
            or actions[1:] != ["Wave", "Marker", "Wave", "Marker", "Settle"]):
        raise RuntimeError(output[-3000:])
    counts = [[int(i) for i in re.search(key + r" = <<([^>]+)>>", last)[1].split(",")]
              for key in ("uploads", "echoes", "probes")]
    print(violation, "heads", list(map(sum, zip(*counts))), "uploads", counts[0])


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    for witness in ("NoRepeat", "NoQuietOnly", "NoTwo", "NoThree"):
        check(witness)
    check(miscount=True, weak=True)
    check(miscount=True)
