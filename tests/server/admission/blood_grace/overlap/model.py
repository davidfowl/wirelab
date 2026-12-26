"""Run the pinned TLC and check the shape of both ranked counterexamples."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...blood_recheck.model import JAR, PIN

HERE = Path(__file__).parent
ARMS = ("stock", "age", "ranked", "due")


def explore(policy, check):
    if sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Overlap.tla", tmp)
        Path(tmp, "Overlap.cfg").write_text(
            f'SPECIFICATION Spec\nCONSTANT Policy = "{policy}"\nINVARIANT Accounting\n' + check + "\n")
        p = subprocess.run(["java", f"-Djava.io.tmpdir={tmp}", "-Xmx256m", "-cp", str(JAR), "tlc2.TLC", "-workers", "1",
                            "-fp", "0", "Overlap"], cwd=tmp, text=True, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=60)
    output = p.stdout
    violation = policy == "ranked" and check.startswith("INVARIANT")
    expected = f"Invariant {check.split()[1]} is violated" if violation else "No error has been found"
    if expected not in output or (p.returncode == 0) == violation:
        raise ValueError(output[-1500:])
    count = re.search(r"([0-9]+) distinct states found", output).group(1)
    steps = []
    if violation:
        # TLC can label the whole transition Work. Check the valuations.
        states = re.split(r"^State [0-9]+: ", output, flags=re.M)[1:]
        for state in states:
            tick = int(re.search(r"tick = (\d+)", state).group(1))
            sets = [frozenset(re.findall(r'"(\w+)"', re.search(
                key + r" = \{([^}]*)\}", state).group(1))) for key in ("chosen", "retired", "free")]
            steps.append((tick, *sets))
        empty, young, both = set(), {"silent"}, {"silent", "answered"}
        prefix = [(150, empty, empty, empty), (150, young, empty, empty),
                  (300, young, empty, empty), (300, both, empty, empty)]
        if steps[:4] != prefix:
            raise ValueError(steps)
        if check.endswith("OneRelease"):
            if len(steps) != 8 or steps[-1] != (300, both, both, both):
                raise ValueError(steps)
        elif len(steps) != 4:
            raise ValueError(steps)
    print(policy, check, count, "states", "silent, cross floor, answered" if steps else "pass")
    return steps


if __name__ == "__main__":
    for arm in ARMS:
        for property_ in ("PROPERTY Progress", "INVARIANT OneSelection", "INVARIANT OneRelease"):
            explore(arm, property_)
