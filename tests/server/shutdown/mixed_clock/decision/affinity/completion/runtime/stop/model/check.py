"""Check stop observation and require the ordering counterexamples."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(claim="", skip=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("StopLine.tla"), work)
        Path(work, "StopLine.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT SkipJoin = {str(skip).upper()}
INVARIANTS Joined Ordered {claim}
PROPERTY Progress
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-seed", "1", "-fp", "0", "StopLine"],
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
        "LateImpliesLateResult": ({"read", "written", "result"} <= early
                                  and "elapsed" in done and not early & {"returned", "elapsed"}),
        "NoHostDelay": "dumped" in early and {"write", "elapsed"} <= done - early,
        "LateImpliesEarlyResult": "begin" in early and "result" in done - early,
        "WriteFirst": "read" in done and "written" not in done,
        "ReadFirst": "written" in done and "read" not in done,
        "Joined": "write" in done and not done & {"reportsDone", "joined"},
    }
    if not witness[violation]:
        raise RuntimeError(last)
    print(violation, "rejected", sorted(early if "cut" in done else done))


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check()
    for claim in ("LateImpliesLateResult", "LateImpliesEarlyResult", "NoHostDelay",
                  "WriteFirst", "ReadFirst"):
        check(claim)
    check(skip=True)
