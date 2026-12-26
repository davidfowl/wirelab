"""Check the interval policy and retain the limits of its progress claim."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(mode, extra, violation="", *terms):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Interval.tla"), work)
        Path(work, "Interval.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT Mode = "{mode}"
INVARIANT Credit
PROPERTY Progress
{extra}
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Interval"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    marker = violation or "No error has been found"
    if bool(run.returncode) != bool(violation) or marker not in output:
        raise ValueError(output[-3000:])
    trace = output.rsplit("State ", 1)[-1]
    if "Temporal" in marker:
        start = re.search(r"Back to state (\d+):", output)
        if not start:
            raise ValueError(output[-3000:])
        trace = output.split(f"State {start[1]}:", 1)[1]
        if ("held = {}" in trace or "<Call " in trace or "<Grant " not in trace
                or (mode == "interval" and ('event = "full"' in trace or "history = 0" in trace))):
            raise ValueError(trace)
    if not all(term in trace for term in terms):
        raise ValueError(trace)
    count = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print(mode, marker, terms or count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("interval", "INVARIANTS Count Exact\nPROPERTY Recurring")
    check("erase", "INVARIANT Count", "Invariant Count is violated", 'event = "grant"', "history = 1")
    check("charge", "INVARIANT Exact", "Invariant Exact is violated", 'event = "tiny"', "owed = {}")
    check("early", "INVARIANTS Count Exact", "Invariant Exact is violated", "history = 7", "owed = {}")
    check("interval", "INVARIANT AlwaysIdle", "Invariant AlwaysIdle is violated", 'event = "busy"')
    check("bit", "PROPERTY Recurring", "Temporal properties were violated", 'event = "full"')
    check("interval", "PROPERTY AlwaysReset", "Temporal properties were violated", 'event = "tiny"')
