"""Check the write handback and require specific wake and ordering failures."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from tests.server.admission.short_chunks.model import JAR, PIN


def run(linger, fault, violation=None, steps=""):
    with tempfile.TemporaryDirectory() as directory:
        shutil.copy(Path(__file__).with_name("Wake.tla"), directory)
        Path(directory, "Wake.cfg").write_text(
            f'SPECIFICATION Spec\nCONSTANTS Fault = "{fault}" Linger = "{linger}"\n'
            'INVARIANTS NoLostWake Order\nPROPERTY Progress\n')
        proc = subprocess.run(
            ["java", "-XX:ActiveProcessorCount=1", "-Xmx192m", "-XX:+UseParallelGC", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "Wake"], cwd=directory, timeout=180,
            text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    expected = f"Invariant {violation} is violated" if violation else "No error has been found"
    if (proc.returncode != 0) != bool(violation) or expected not in proc.stdout:
        raise ValueError(proc.stdout[-3000:])
    trace = re.findall(r"^State \d+: <(\w+)", proc.stdout, re.M)
    if violation:
        last = proc.stdout.rsplit("State ", 1)[-1]
        witness = ('pc = "parked"', "edge = FALSE", "recorded = FALSE", "writable = TRUE") \
            if violation == "NoLostWake" else ('wire = <<"first", "first">>',)
        if trace != steps.split() or not all(field in last for field in witness):
            raise ValueError(proc.stdout[-3000:])
    states = [line for line in proc.stdout.splitlines() if "distinct states found" in line][-1]
    print(f"linger={linger} fault={fault}", expected, states, " -> ".join(trace), flush=True)


if __name__ == "__main__":
    if sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("unexpected TLC jar")
    for linger in ("none", "once", "either"):
        run(linger, "none")
    run("none", "skip", "NoLostWake", "Initial Blocked Read Report Forget PutBack")
    run("none", "drop", "NoLostWake", "Initial Blocked Forget BlockedAgain Read Report PutBack")
    run("once", "drop", "NoLostWake", "Initial Blocked Forget BlockedAgain Poll Read Report PutBack")
    run("none", "rewind", "Order",
        "Initial Read Write Blocked Forget BlockedAgain PutBack Read Report Dispatch Write")
