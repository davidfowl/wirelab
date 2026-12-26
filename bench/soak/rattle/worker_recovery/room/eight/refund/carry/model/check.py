"""Check packed refunds and require the controlled failures."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...model.check import JAR, PIN


def check(mode, reason="", *terms, extra=""):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(Path(__file__).with_name("Carry.tla"), work)
        Path(work, "Carry.cfg").write_text(f"""SPECIFICATION Spec
CONSTANT Mode = "{mode}"
INVARIANT Exact
PROPERTY Progress
{extra}
""")
        run = subprocess.run(
            ["java", "-Xmx128m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Carry"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = run.stdout
    marker = reason or "No error has been found"
    trace = output if "Temporal" in reason else output.rsplit("State ", 1)[-1]
    if (bool(run.returncode) != bool(reason) or marker not in output
            or not all(term in trace for term in terms)):
        raise ValueError(output[-3000:])
    if "Temporal" in reason:
        start = re.search(r"Back to state (\d+):", trace)
        loop = trace.split(f"State {start[1]}:", 1)[1]
        if ("history = FALSE" in loop or "held = <<0, 0>>" in loop
                or not all(f"<{step} " in loop for step in ("Reserve", "Refund", "Finish"))):
            raise ValueError(loop)
    count = next(s for s in reversed(output.splitlines()) if "distinct states found" in s)
    print(mode, marker, terms or count, flush=True)


if __name__ == "__main__":
    if hashlib.sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("Use the pinned TLC jar")
    check("atomic", extra="INVARIANT Ledger")
    check("last", "Invariant Exact is violated", 'event = "miss"')
    check("charge", "Invariant Exact is violated", 'event = "extra"')
    check("load", "Invariant Exact is violated", 'event = "miss"')
    check("atomic", "Invariant IdleAtCall is violated", 'event = "busy"', extra="INVARIANT IdleAtCall")
    check("atomic", "Temporal properties were violated", "Back to state", "history = TRUE",
          extra="PROPERTY AlwaysClean")
