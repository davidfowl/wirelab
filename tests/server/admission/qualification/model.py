"""Check the aggregate-credit proofs and bounded concurrent histories offline."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from .aggregate import STAGES

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[4] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def proof(stages):
    # Compare the stable free balances and incumbent counts used by the
    # native driver. The ready and fresh-reuse probes are outside the model.
    samples = [(free, peers) for _, free, _, peers in stages[1:-1]]
    source = (HERE / "Ledger.lean").read_text()
    source += f"\nexample : Ledger.stable = some {samples} := by decide\n"
    subprocess.run(["lean", "-DwarningAsError=true", "--stdin"], input=source,
                   text=True, check=True, timeout=90)


def check(fault, violation=None, omit_bound=False):
    spec = "Base" if fault == "unfair" else "Spec"
    config = f"""SPECIFICATION {spec}
CONSTANT Fault = "{fault}"
INVARIANTS {"" if omit_bound else "Bound"} Accounting Serial
PROPERTY Recovery
"""
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        shutil.copy(HERE / "Ledger.tla", work)
        (work / "Ledger.cfg").write_text(config)
        result = subprocess.run(
            ["java", f"-Djava.io.tmpdir={work}", "-Xmx192m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Ledger"], cwd=work, timeout=90,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    output = result.stdout
    expected = ("Temporal properties were violated" if violation == "Recovery" else
                f"Invariant {violation} is violated" if violation else "No error has been found")
    if expected not in output or bool(result.returncode) != bool(violation):
        raise ValueError(output[-3000:])
    if violation:
        balances = re.findall(r"^/\\ free = (-?\d+)$", output, re.M)
        if violation == "Recovery":
            if "Stuttering" not in output:
                raise ValueError(output[-3000:])
        else:
            traces = {"early": [0, 2, -1], "double": [0, 4], "leak": [0, 0], "parallel": [0, 2, 4, 1]}
            if list(map(int, balances)) != traces[fault]:
                raise ValueError(output[-3000:])
        print(fault, "free", balances)
    count = next(line for line in output.splitlines() if "distinct states found" in line)
    print(fault, "without Bound" if omit_bound else "full", expected, count, flush=True)


if __name__ == "__main__":
    proof(STAGES)
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    check("none")
    check("early", "Bound")
    check("early", omit_bound=True)
    check("double", "Accounting")
    check("leak", "Accounting")
    check("parallel", "Serial")
    check("unfair", "Recovery")
