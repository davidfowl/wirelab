"""Replay TLC's complete report sequences and every truncated prefix through #235."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ..model.check import JAR, PIN
from ..runtime_async.replay import first_outcome

HERE = Path(__file__).resolve().parent


def check(target="", writer=1):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE.parent/"runtime_async/report/model/Reports.tla", work)
        shutil.copy(HERE/"Recovery.tla", work)
        Path(work, "Recovery.cfg").write_text(f"""SPECIFICATION Run
CONSTANTS Consume = FALSE Target = "{target}" NextWriter = {writer}
INVARIANTS Evidence PrefixKept Identified {"Absent" if target else ""}
PROPERTY Terminates
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Recovery"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    if not target:
        if run.returncode or "No error has been found" not in output:
            raise ValueError(output[-3000:])
        print(next(line for line in reversed(output.splitlines()) if "distinct states found" in line))
        return

    last = output.rsplit("State ", 1)[-1]
    reports = re.search(r"\blines = <<(.*?)>>", last, re.S)
    if (not run.returncode or "Invariant Absent is violated" not in output or not reports
            or f'result = "{target}"' not in last or "pending = 14" not in last):
        raise ValueError(output[-3000:])
    lines = tuple(json.loads("[" + reports[1] + "]"))
    if first_outcome(lines) != target or lines[1] != ("interrupted 1" if writer == 1 else target + " 2"):
        raise ValueError(lines)
    for length in range(len(lines)):
        try:
            first_outcome(lines[:length])
        except ValueError:
            continue
        raise ValueError("Accepted a truncated report sequence")
    print(lines)
    return lines


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    witnesses = {check(target, writer) for target in ("written", "interrupted") for writer in (1, 2)}
    if len(witnesses) != 4:
        raise ValueError("Missing recovery order")
