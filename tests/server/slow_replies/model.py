"""Check the serial handoff model and require three distinct counterexamples."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from tests.server.admission.short_chunks.model import JAR, PIN


def run(fault, violation):
    with tempfile.TemporaryDirectory() as directory:
        shutil.copy(Path(__file__).with_name("Replies.tla"), directory)
        Path(directory, "Replies.cfg").write_text(
            f'SPECIFICATION Spec\nCONSTANT Fault = "{fault}"\n'
            'INVARIANTS Accounting Order Oldest Partition\nPROPERTY Progress\n')
        proc = subprocess.run(
            ["java", "-XX:ActiveProcessorCount=2", "-Xmx192m", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Replies"], cwd=directory, timeout=180,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    expected = f"Invariant {violation} is violated" if violation else "No error has been found"
    if (proc.returncode != 0) != bool(violation) or expected not in proc.stdout:
        raise ValueError(proc.stdout[-2000:])
    trace = re.findall(r"^State \d+: <(\w+)", proc.stdout, re.M)
    states = [line for line in proc.stdout.splitlines() if "distinct states found" in line][-1]
    print(fault, expected, states, " -> ".join(trace), flush=True)


if __name__ == "__main__":
    if sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    for mutation, error in (("none", None), ("newest", "Oldest"), ("leak", "Accounting"), ("early", "Order")):
        run(mutation, error)
