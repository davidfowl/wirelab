"""Check the full-listener wake, its timer fallback and two-turn witnesses."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from .....model import PIN, require


def check(jar, fault="none", expected="", *terms, extra=""):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Wake.tla"), tmp)
        Path(tmp, "Wake.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS Recheck Immediate Spacing Fallback {extra}
PROPERTY Progress
''')
        args = ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                "-fp", "0", "-seed", "1", "Wake"]
        run = subprocess.run(args, cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    last = run.stdout.rsplit("State ", 1)[-1]
    if expected == "spin":
        marker = "Temporal properties were violated"
        last = run.stdout.rsplit("State ", 2)[-2] + last
    require(marker in run.stdout and bool(run.returncode) == bool(expected)
            and all(term in last for term in terms), run.stdout[-2200:])
    count = next(s for s in reversed(run.stdout.splitlines()) if "distinct states found" in s)
    print(fault, marker, terms or count, flush=True)


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    require(sha256(jar.read_bytes()).hexdigest() == PIN, "use pinned TLC")
    check(jar)
    check(jar, "early", "Recheck", 'stage = "refill"', "notice = 1", "now = 1")
    check(jar, "stale", "Recheck", 'stage = "notice"')
    check(jar, "ignore", "Immediate", 'stage = "woken"', "now = 1", "due = 2")
    check(jar, "noTimer", "Fallback", 'mode = "failed"', "due = 99")
    check(jar, "rush", "Spacing", 'stage = "gap"', "filled = 1")
    check(jar, "spin", "spin", "Back to state", 'stage = "armed"', 'stage = "event"')
    check(jar, "none", "NoShortcut", "last = 4", extra="NoShortcut")
    check(jar, "none", "NoRecovery", "last = 5", extra="NoRecovery")
    check(jar, "none", "SevenEnough", "now = 7", "filled = 1", extra="SevenEnough")
