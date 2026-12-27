"""Check paired observations and require specific counterexamples."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..model import PIN, require


def check(jar, fault="none", expected="", *terms, extra=""):
    with TemporaryDirectory() as tmp:
        shutil.copy(Path(__file__).with_name("Pair.tla"), tmp)
        Path(tmp, "Pair.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS Guards Live Separated Grace Spacing {extra}
PROPERTY Progress
''')
        args = ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                "-fp", "0", "-seed", "1", "Pair"]
        run = subprocess.run(args, cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
    marker = f"Invariant {expected} is violated" if expected else "No error has been found"
    last = run.stdout.rsplit("State ", 1)[-1]
    require(marker in run.stdout and bool(run.returncode) == bool(expected)
            and all(term in last for term in terms), run.stdout[-1600:])
    count = next(s for s in reversed(run.stdout.splitlines()) if "distinct states found" in s)
    print(fault, marker, terms or count, flush=True)


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    require(sha256(jar.read_bytes()).hexdigest() == PIN, "use pinned TLC")
    check(jar, extra="Earliest")
    check(jar, "old")
    check(jar, "old", "Earliest", 'phase = "look"', extra="Earliest")
    check(jar, "rush", "Separated", 'phase = "look"')
    check(jar, "grace", "Grace", "filled = 1")
    check(jar, "floor", "Spacing", "filled = 1")
    for fault, step in (("force", "finish"), ("cached", "look"), ("blind", "turn")):
        check(jar, fault, "Guards", 'gate = "empty"', f'violation = "{step}"')
    check(jar, "skip", "Guards", 'violation = "readable"', "readable = TRUE")
    check(jar, "none", "NoRecovery", "turn = 185", "notice = 135", extra="NoRecovery")
