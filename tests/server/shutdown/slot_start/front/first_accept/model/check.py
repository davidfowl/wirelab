"""Check both publications, including a synchronous first accept or retry."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[7] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(fault, failure=None, witness=()):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE / "FirstAccept.tla", work)
        Path(work, "FirstAccept.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT Fault = "{fault}"
INVARIANTS Committed Agreement OffStack
PROPERTY Progress
""")
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "FirstAccept"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = result.stdout
    marker = failure or "No error has been found"
    last = output.rsplit("State ", 1)[-1]
    if (bool(result.returncode) != bool(failure) or marker not in output
            or not all(term in last for term in witness)):
        raise ValueError(output[-3000:])
    if fault in ("socket", "retry") and f'"{fault}"' not in output.rsplit("State ", 2)[-2]:
        raise ValueError(output[-3000:])
    trace = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    count = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    print(fault, marker, " -> ".join(trace) or count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("none")
    for path in ("socket", "retry"):
        check(path, "Invariant OffStack is violated", ("onStack = TRUE", '"dispatch"'))
    check("skip", "Deadlock reached", ("stopped = TRUE", 'signals = <<TRUE>>', '"waiting"'))
    check("early", "Invariant Committed is violated", ("pool = FALSE", "registered = 2", "signals = <<TRUE>>"))
    check("flip", "Invariant Agreement is violated", ("signals = <<FALSE, TRUE>>",))
