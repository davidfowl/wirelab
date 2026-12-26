"""Require contrasting token and CPU traces on the same successful write."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(claim="", switch=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("WorkerClock.tla"), work)
        Path(work, "WorkerClock.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Switch = {str(switch).upper()}
INVARIANTS SameWorker Accounting {claim}
PROPERTY Progress
''')
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-fp", "0", "WorkerClock"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    violation = "SameWorker" if switch else claim
    if not violation:
        if run.returncode or "No error has been found" not in output:
            raise RuntimeError(output[-3000:])
        print(next(s for s in reversed(output.splitlines()) if "distinct states found" in s))
        return
    actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)[1:]
    path = {"NoInline": ["Inline"], "NoPool": ["Post", "OtherWork"], "NoSwitch": ["Post"]}
    if (not run.returncode or f"Invariant {violation} is violated" not in output
            or actions[-3:] != ["Before", "Reset", "After"]
            or (claim in path and actions[:-3] != path[claim])):
        raise ValueError(output[-3000:])
    print(violation, "rejected", " -> ".join(actions))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    for witness in ("NoInline", "NoPool", "NoSwitch", "OnlyReset"):
        check(witness)
    check(switch=True)
