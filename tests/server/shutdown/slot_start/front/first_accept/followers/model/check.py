"""Check the deferred publisher and require each controlled failure."""
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from ...model.check import HERE, JAR, PIN


def check(fault, reason="", *fields, extra=""):
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(HERE / "FirstAccept.tla", work)
        shutil.copy(Path(__file__).with_name("Followers.tla"), work)
        Path(work, "Followers.cfg").write_text(f'''SPECIFICATION Launch
CONSTANT Fault = "{fault}"
INVARIANTS Committed Agreement OffStack Posting AfterStop {extra}
PROPERTY Progress
''')
        result = subprocess.run(
            ["java", "-Xmx128m", "-XX:TieredStopAtLevel=1", "-XX:+UseSerialGC",
             f"-Djava.io.tmpdir={work}", "-cp", str(JAR), "tlc2.TLC",
             "-workers", "1", "-fp", "0", "-seed", "1", "Followers"],
            cwd=work, text=True, timeout=60, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = result.stdout
    marker = reason or "No error has been found"
    last = output.rsplit("State ", 1)[-1]
    if (bool(result.returncode) != bool(reason) or marker not in output
            or any(term not in last for term in fields)):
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
        check(path, "Invariant OffStack is violated", "onStack = TRUE", '"dispatch"')
    check("early", "Invariant Committed is violated", "pool = FALSE", "registered = 2")
    check("flip", "Invariant Agreement is violated", "signals = <<FALSE, TRUE>>")
    check("rollback", "Invariant Posting is violated", "pool = FALSE", "posted = TRUE")
    stuck = ("Deadlock reached", "signals = <<TRUE>>", "posted = TRUE", '"waiting"')
    check("skip", *stuck, "during = TRUE", "cancelled = TRUE")
    check("wrong", "Invariant Agreement is violated", "cancelled = TRUE", "signals = <<TRUE, FALSE>>")
    check("peer", *stuck, '"pending"', "stopped = FALSE")
    check("handler", *stuck, '"dispatch"', "serving = TRUE", "stopped = FALSE")
    check("none", "Invariant NoPendingStop is violated", 'phase = <<"exit", "exit">>',
          "during = TRUE", "signals = <<TRUE, TRUE>>", extra="NoPendingStop")
    check("none", "Invariant FirstHasPriority is violated", 'phase = <<"waiting", "dispatch">>',
          "posted = TRUE", extra="FirstHasPriority")
