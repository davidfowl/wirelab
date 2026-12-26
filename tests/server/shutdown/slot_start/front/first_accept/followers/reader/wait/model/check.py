"""Require both clock orders, a late receiver and three broken helper gates."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ....model.check import JAR, PIN


def check(mode, claim=""):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("ReaderWait.tla"), work)
        Path(work, "ReaderWait.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT Mode = "{mode}"
INVARIANTS Ordered Ready {claim}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "ReaderWait"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    violation = {"early": "Ready", "unrelated": "Ready", "cycle": "Deadlock"}.get(mode, claim)
    if not violation:
        if run.returncode or "No error has been found" not in output:
            raise RuntimeError(output[-3000:])
        print(mode, next(s for s in reversed(output.splitlines()) if "distinct states found" in s))
        return
    marker = "Deadlock reached" if mode == "cycle" else f"Invariant {violation} is violated"
    if not run.returncode or marker not in output:
        raise RuntimeError(output[-3000:])
    state = output.rsplit("State ", 1)[-1]
    done = set(re.findall(r'"(\w+)"', state.split("}", 1)[0]))
    witness = {
        "ReaderFirst": "written" in done and "mark" not in done,
        "WrittenFirst": "reply" in done and "written" not in done,
        "ReplyFirst": {"bytes", "written", "sleep"} <= done and "reply" not in done,
        "Ready": ({"mark", "armed"} <= done and not done & {"recv", "sleep"}
                  and ("seen" in done) == (mode == "unrelated")),
        "Deadlock": done == {"gets", "mark", "recv", "sleep", "seen"},
    }
    if not witness[violation]:
        raise RuntimeError(state)
    print(mode, violation, sorted(done))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    for schedule in ("ordinary", "waiting"):
        check(schedule)
        check(schedule, "WrittenFirst")
        check(schedule, "ReplyFirst")
    check("ordinary", "ReaderFirst")
    check("early")
    check("unrelated")
    check("cycle")
