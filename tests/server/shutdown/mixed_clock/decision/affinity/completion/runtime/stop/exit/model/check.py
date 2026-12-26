"""Check paused-writer exit and require both deadline gaps and both races."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(claim="", skip=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("PausedExit.tla"), work)
        Path(work, "PausedExit.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT SkipJoin = {str(skip).upper()}
INVARIANTS Ordered Joined {claim}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-fp", "0", "PausedExit"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    violation = "Joined" if skip else claim
    if not violation:
        if run.returncode or "No error has been found" not in output:
            raise RuntimeError(output[-3000:])
        print(next(s for s in reversed(output.splitlines()) if "distinct states found" in s))
        return
    if not run.returncode or f"Invariant {violation} is violated" not in output:
        raise RuntimeError(output[-3000:])
    last = output.rsplit("State ", 1)[-1]
    events = {key: set(re.findall(r'"(\w+)"', value))
              for key, value in re.findall(r"(early|done) = \{([^}]*)\}", last)}
    done, early = events["done"], events["early"]
    witness = {
        "PromptForward": "entered" in early and {"forward", "stop"} <= done - early,
        "PromptRelease": ({"awaitExit", "returning", "reported", "seen", "closed"} <= early
                          and {"released", "stop"} <= done - early),
        "CancelFirst": "awaitExit" in done and "cancelReturned" not in done,
        "AwaitFirst": "cancelReturned" in done and "awaitExit" not in done,
        "ReportFirst": "result" in done and "interrupted" not in done,
        "DisposeFirst": "reported" in done and "disposed" not in done,
        "Joined": {"result", "stop"} <= done and not done & {"interrupted", "joined"},
    }
    if not witness[violation]:
        raise RuntimeError(last)
    print(violation, "rejected", sorted(early if "cut" in done else done))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    for claim in ("PromptForward", "PromptRelease", "CancelFirst", "AwaitFirst",
                  "ReportFirst", "DisposeFirst"):
        check(claim)
    check(skip=True)
