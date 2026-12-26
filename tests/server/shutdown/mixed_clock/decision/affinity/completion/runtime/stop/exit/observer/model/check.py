"""Require both first-sample cuts and reject a skipped join and a cyclic hold."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(deferred, fault="none", claim=""):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Observer.tla"), work)
        Path(work, "Observer.cfg").write_text(f"""SPECIFICATION Spec
CONSTANTS Deferred = {str(deferred).upper()} Fault = "{fault}"
INVARIANTS Joined Ordered Placement {claim}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-fp", "0", "Observer"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    mode = "joined" if deferred else "inline"
    marker = {"skip": "Invariant Joined is violated", "hold": "Deadlock reached"}.get(fault)
    if claim:
        marker = f"Invariant {claim} is violated"
    if not marker:
        if run.returncode or "No error has been found" not in output:
            raise RuntimeError(output[-3000:])
        print(mode, next(s for s in reversed(output.splitlines()) if "distinct states found" in s))
        return
    if not run.returncode or marker not in output:
        raise RuntimeError(output[-3000:])
    last = output.rsplit("State ", 1)[-1]
    events = {key: set(re.findall(r'"(\w+)"', value))
              for key, value in re.findall(r"(early|done) = \{([^}]*)\}", last)}
    done, early = events["done"], events["early"]
    if claim:
        correct = ({"callback", "start2", "otherReports"} <= early and {"end2", "stop"} <= done - early
                   and ({"listener", "interrupted", "otherReports", "joined"} <= early
                        if deferred else "entered" not in early))
    elif fault == "skip":
        correct = {"listener", "joined"} <= done and "interrupted" not in done
    else:
        correct = ({"interrupted", "released", "returned"} <= done
                   and not done & {"otherReports", "joined", "start2"})
    if not correct:
        raise RuntimeError(last)
    print(mode, marker, sorted(early if claim else done))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    for after in (False, True):
        check(after)
        check(after, claim="NoCutInside")
    check(True, "skip")
    check(True, "hold")
