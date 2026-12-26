"""Check #157 and require both the old loss and the remaining #151 race."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from tests.server.admission.cancel_window.model import JAR, PIN

HERE = Path(__file__).resolve().parent


def check(fault="none", violation=None, steps=None):
    config = (HERE / "Recheck.cfg").read_text().replace('"none"', f'"{fault}"')
    if violation == "FinalGap":
        config += "INVARIANT FinalGap\n"
    with tempfile.TemporaryDirectory() as folder:
        shutil.copy(HERE / "Recheck.tla", folder)
        Path(folder, "Recheck.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={folder}", "-Xmx256m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Recheck"], cwd=folder,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
    expected = f"Invariant {violation} is violated" if violation else "No error has been found"
    trace = re.findall(r"^State \d+: <(\w+) ", result.stdout, re.M)
    if ((result.returncode == 0) != (violation is None) or expected not in result.stdout
            or (steps and trace != ["Initial", *steps])):
        raise ValueError(result.stdout[-3000:])
    counts = [line for line in result.stdout.splitlines() if "distinct states found" in line][-1]
    print(f"{fault}: {expected}. {counts}", flush=True)
    if trace:
        print(" -> ".join(trace), flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check()
    check("skip", "QueuedSurvives", ["Arrive", "Check"])
    check("none", "FinalGap", ["Check", "Arrive", "Shutdown"])
