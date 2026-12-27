"""Check the last due sweep without relying on a later timer or a client FIN."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[4] / "scratch/tla2tools.jar")).resolve()


def check(fault, properties, expected="No error has been found"):
    config = f'''SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANT Drained
PROPERTIES {properties}
'''
    with TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Keeper.tla", tmp)
        Path(tmp, "Keeper.cfg").write_text(config)
        run = subprocess.run(
            ["java", f"-Djava.io.tmpdir={tmp}", "-Xmx192m", "-cp", str(JAR),
             "tlc2.TLC", "-workers", "1", "-fp", "0", "Keeper"],
            cwd=tmp, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
    if expected not in run.stdout or (run.returncode == 0) != expected.startswith("No error"):
        raise ValueError(run.stdout[-2500:])
    counts = next(line for line in reversed(run.stdout.splitlines()) if "distinct states found" in line)
    print(fault, properties, expected, counts)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88":
        raise ValueError("unexpected TLC jar")
    check("none", "Prompt Rest")
    # Check each temporal obligation separately to identify the failed one.
    for fault, missed, kept in (("old", "Prompt", "Rest"), ("spin", "Rest", "Prompt")):
        check(fault, kept)
        check(fault, missed, "Temporal properties were violated")
    check("early", "Prompt Rest", "Invariant Drained is violated")
