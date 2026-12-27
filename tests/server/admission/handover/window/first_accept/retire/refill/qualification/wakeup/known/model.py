"""Check the distinction between an observation failure and confirmed emptiness."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..model import PIN, require


def check(jar, conflate=False, extra="", expected=""):
    with TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Probe.tla"), work)
        Path(work, "Probe.cfg").write_text(f"""SPECIFICATION {"Original" if expected == "terminal" else "Spec"}
CONSTANT Conflate = {str(conflate).upper()}
INVARIANTS Fallback {extra}
PROPERTY Progress
""")
        command = ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                   f"-Djava.io.tmpdir={work}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                   "-fp", "0", "-seed", "1", "Probe"]
        result = subprocess.run(command, cwd=work, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=90)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    if expected == "terminal":
        require(result.returncode and "Deadlock reached" in result.stdout and
                'state = "notice"' in result.stdout.rsplit("State ", 1)[-1], result.stdout[-1200:])
        print("Original terminal deadlock reproduced")
        return
    require(marker in result.stdout and bool(result.returncode) == bool(expected), result.stdout[-1600:])
    if expected:
        last = result.stdout.rsplit("State ", 1)[-1]
        tick = 0 if conflate else 4
        require(f"now = {tick}" in last and f"failedUntil = {2 if conflate else 4}" in last, last)
    print(marker, next(s for s in result.stdout.splitlines() if "distinct states found" in s))


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    require(sha256(jar.read_bytes()).hexdigest() == PIN, "use pinned TLC")
    check(jar, expected="terminal")
    check(jar)
    check(jar, conflate=True, expected="Fallback")
    check(jar, extra="Recovered", expected="Recovered")
