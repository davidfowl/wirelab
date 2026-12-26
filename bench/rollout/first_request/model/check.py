"""Check shutdown and distinguish it from uninterrupted first replies."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR = Path(os.getenv("TLC_JAR", HERE.parents[4] / "scratch/tla2tools.jar")).resolve()
PIN = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def run(checks, drop=False):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE / "FirstGet.tla", work)
        Path(work, "FirstGet.cfg").write_text(
            f"SPECIFICATION Spec\nCONSTANT DropReply = {str(drop).upper()}\n{checks}\n")
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "FirstGet"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = result.stdout
    trace = re.findall(r"^State \d+: <(\w+) ", output, re.M)
    last = output.rsplit("State ", 1)[-1]
    invariant = checks.removeprefix("INVARIANT ") if checks.startswith("INVARIANT ") else None
    if drop:
        ok = ("Temporal properties were violated" in output and
              all(a in trace for a in ("Admit", "Dispatch", "CloseGate", "Discard", "Read")))
    elif invariant:
        timing = (('opened = "requested"', 'sent = "requested"') if invariant == "Continuity"
                  else ('acceptedAtSend = TRUE', 'sent = "serving"'))
        ok = (f"Invariant {invariant} is violated" in output and
              len(trace) == 12 and
              all(a in trace for a in ("RequestStop", "Connect", "Send", "Accept", "CloseGate", "Retire",
                                       "Exit", "QueueMarker", "StartB", "MarkerReply", "Read")) and
              trace.index("Read") < trace.index("QueueMarker") < trace.index("StartB") and
              all(x in last for x in (*timing, 'readBeforeMarker = TRUE', 'owner = "A"',
                                      'read = "noReply"', 'host = "ready"')))
    else:
        ok = "No error has been found" in output
    if not ok or bool(result.returncode) != (drop or invariant is not None):
        raise RuntimeError(output[-4000:])
    count = next(line for line in reversed(output.splitlines()) if "distinct states found" in line)
    print(checks, " -> ".join(trace) or count)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    run("PROPERTY Progress Drain PreserveQueue")
    run("INVARIANT Continuity")
    run("INVARIANT BeforeStop")
    run("PROPERTY Drain", drop=True)
