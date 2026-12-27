"""Prove the local choice and check the bounded interleavings and both faults."""
from hashlib import sha256
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[5] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(fault, initial, writes):
    with TemporaryDirectory() as tmp:
        shutil.copy(HERE / "Stamp.tla", tmp)
        Path(tmp, "Stamp.cfg").write_text(
            f'SPECIFICATION Spec\nCONSTANTS Fault = "{fault}" Initial = {initial}\n'
            'INVARIANT Fresh\nPROPERTY Progress\n')
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={tmp}", "-XX:ActiveProcessorCount=2", "-Xmx128m",
             "-XX:+UseParallelGC", "-cp", str(JAR),
             "tlc2.TLC", "-workers", "1", "-fp", "0", "Stamp"],
            cwd=tmp, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90)
    output = result.stdout
    failure = fault != "none"
    expected = "Invariant Fresh is violated" if failure else "No error has been found"
    if expected not in output or (result.returncode != 0) != failure:
        raise ValueError(output[-3000:])
    trace = re.findall(r"^State \d+: <(\w+)", output, re.M)
    if failure and (trace.count("Publish") != writes or trace[-1:] != ["Copy"]):
        raise ValueError(output[-3000:])
    counts = [line for line in output.splitlines() if "distinct states found" in line][-1]
    print(fault, expected, counts, " -> ".join(trace), flush=True)


if __name__ == "__main__":
    if sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    subprocess.run(["lean", "-DwarningAsError=true", HERE / "Fresh.lean"], check=True, timeout=90)
    check("none", "{0, 2}", None)
    check("reread", "{0}", 2)
    check("rollback", "{2}", 0)
