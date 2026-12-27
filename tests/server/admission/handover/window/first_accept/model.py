"""Two incumbent prefixes with and without a spare place."""
from hashlib import sha256
from pathlib import Path
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ...clock.replay import require
from ..watch.batch.departures.model import PIN


def check(jar, spare, fault="none", full=False):
    expected = ("Invariant Safe is violated" if fault != "none" else
                "Invariant Full is violated" if full and spare else "No error has been found")
    with TemporaryDirectory() as tmp:
        model = Path(shutil.copy(Path(__file__).with_name("Places.tla"), tmp))
        if fault == "noStop":
            # Keep the first model's terminal deadlock as a control.
            model.write_text(model.read_text().replace(r"[Step \/ Done]_vars", "[Step]_vars"))
            expected = "Deadlock reached"
        Path(tmp, "Places.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Spare = {spare}
CONSTANT Fault = "{fault}"
INVARIANT Safe
PROPERTY Progress
''' + ("INVARIANT Full\n" if full else ""))
        args = ["java", "-Xmx96m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
                f"-Djava.io.tmpdir={tmp}", "-cp", str(jar), "tlc2.TLC", "-workers", "1",
                "-fp", "0", "-seed", "1", "Places"]
        run = subprocess.run(args, cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    require(expected in run.stdout and bool(run.returncode) == (expected != "No error has been found"), run.stdout[-1200:])
    print(spare, fault, expected, next(l for l in run.stdout.splitlines() if "distinct states" in l))


if __name__ == "__main__":
    jar = Path(os.environ["TLC_JAR"]).resolve()
    require(sha256(jar.read_bytes()).hexdigest() == PIN, "use pinned TLC")
    check(jar, 0, full=True)
    check(jar, 1)
    check(jar, 1, full=True)
    for bug in ("early", "over", "race", "noStop"):
        check(jar, 0, bug)
