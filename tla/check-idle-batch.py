"""Check one-arrival retirement, including delayed release and readers that win."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", ROOT.parents[1] / "scratch/tla2tools.jar")).resolve()
DIGEST = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(fault, expected):
    config = (ROOT / "IdleBatch.cfg").read_text().replace('"none"', f'"{fault}"')
    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(ROOT / "IdleBatch.tla", tmp)
        Path(tmp, "IdleBatch.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={tmp}", "-Xmx256m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC", "-cp", str(JAR),
             "tlc2.TLC", "-workers", "1", "IdleBatch"],
            cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180,
        )
    if expected not in result.stdout or (result.returncode == 0) != (fault == "none"):
        raise RuntimeError(f"{fault}\n{result.stdout[-3000:]}")
    if fault != "none":
        # Check the final counterexample state, not just the failing property.
        final = result.stdout.rsplit("State ", 1)[-1]
        counts = {name: int(value) for name, value in re.findall(r"(\w+) = (\d+)", final)}
        if fault == "old":
            matches = counts["pending"] == 30 and counts["idle"] == 98
        elif fault == "forgetClosing":
            matches = counts["pending"] == 14 and counts["closing"] > 2
        elif fault == "freeLast":
            matches = counts["pending"] == 14 and counts["leaving"] > 2 and counts["closing"] == 0
        else:
            matches = counts["busy"] == 16 and counts["idle"] == 112
        if not matches:
            raise RuntimeError(f"{fault}: unexpected counterexample\n{final}")
    stats = next(line for line in result.stdout.splitlines()
                 if "distinct states found" in line and line[0].isdigit())
    print(f"{fault}: {expected}. {stats}", flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != DIGEST:
        raise RuntimeError("unexpected TLC jar")
    check("none", "No error has been found")
    check("old", "Invariant OneArrival is violated")
    check("forgetClosing", "Invariant OneArrival is violated")
    check("freeLast", "Invariant OneArrival is violated")
    check("neverRetry", "Deadlock reached")
