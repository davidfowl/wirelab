"""Check the bounded follow-up against IdlePool and require the one-pass witness."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ..idle_return.model.check import JAR, PIN
from ..report import require

HERE = Path(__file__).parent


def check(again, witness=False):
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(HERE.parent / "idle_return/model/IdlePool.tla", tmp)
        shutil.copy(HERE / "Retry.tla", tmp)
        Path(tmp, "Retry.cfg").write_text(f"""SPECIFICATION Run
CONSTANT KeepOne = TRUE
CONSTANT AllowSkip = TRUE
CONSTANT Again = {str(again).upper()}
INVARIANTS Accounting Ownership AlwaysReady Twice {"Once" if witness or not again else ""}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={tmp}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Retry"],
            cwd=tmp, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if witness:
        steps = re.findall(r"^State \d+: <(\w+)", output, re.M)[1:]
        require(run.returncode and "Invariant Once is violated" in output
                and steps == ["Claim", "Finish", "Claim"], output[-2500:])
        print("Once violated", " -> ".join(steps))
    else:
        require(not run.returncode and "No error has been found" in output, output[-2500:])
        print("Again", again, next(line for line in output.splitlines() if "distinct states found" in line))


if __name__ == "__main__":
    require(sha256(JAR.read_bytes()).hexdigest() == PIN, "pinned TLC jar required")
    check(False)
    check(True)
    check(True, witness=True)
