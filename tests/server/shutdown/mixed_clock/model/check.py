"""Check the mixed-stop prefix and both incorrect readings of the first line."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[5] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(hold, violation=""):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE / "MixedStop.tla", work)
        Path(work, "MixedStop.cfg").write_text(f'''SPECIFICATION Spec
CONSTANT Hold = "{hold}"
INVARIANTS Evidence Controls {violation}
PROPERTY Progress
''')
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-fp", "0", "MixedStop"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if violation:
        expected = "written" if violation == "MustFail" else "interrupted"
        last = output.rsplit("State ", 1)[-1]
        actions = re.findall(r"^State \d+: <(\w+) ", output, re.M)
        prefix = (["Check", "Expire", "CancelTwo"] if expected == "written"
                  else ["Expire", "CancelTwo", "Check"])
        passed = (run.returncode != 0 and f"Invariant {violation} is violated" in output
                  and f'result = "{expected}"' in last and "first = 3" in last
                  and "read = TRUE" in last and "closed = TRUE" in last
                  and "pipe = <<3>>" in last and actions[-1:] == ["Observe"]
                  and [a for a in actions if a in prefix] == prefix)
        report = f"{violation} rejected, writer 2 {expected}. " + " -> ".join(actions)
    else:
        passed = run.returncode == 0 and "No error has been found" in output
        report = next((s for s in reversed(output.splitlines()) if "distinct states found" in s), "")
    if not passed:
        raise RuntimeError(output[-3000:])
    print(hold, report, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    for mode in ("none", "report", "check"):
        check(mode)
    check("none", "MustFail")
    check("none", "MustSucceed")
    check("report", "MustFail")
    check("check", "MustSucceed")
