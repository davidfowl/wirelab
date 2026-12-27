"""Narrow eligibility over the existing gate and idle-return state machine."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..idle_return.model.check import JAR, PIN
from ..report import require

HERE = Path(__file__).parent


def check(hold=False, fault="none", failed=None):
    with TemporaryDirectory() as root:
        shutil.copy(HERE.parent / "activation" / "Gate.tla", root)
        shutil.copy(HERE.parent / "active_return" / "Active.tla", root)
        shutil.copy(HERE / "Narrow.tla", root)
        n = 4 if fault == "extra" else 3
        rules = "INVARIANTS Ledger Eligible Ready\nPROPERTIES Progress Exact"
        if failed:
            rules = ("PROPERTY " if failed == "Exact" else "INVARIANT ") + failed
        Path(root, "Narrow.cfg").write_text(f"""SPECIFICATION Schedule
CONSTANTS N = {n} Hold = {str(hold).upper()} Fault = "{fault}"
{rules}
""")
        cmd = ["java", "-Xmx192m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
               f"-Djava.io.tmpdir={root}", "-cp", str(JAR), "tlc2.TLC",
               "-workers", "1", "-fp", "0", "-seed", "1", "Narrow"]
        p = subprocess.run(cmd, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=120)
    if failed:
        steps = re.findall(r"^State \d+: <(\w+)", p.stdout, re.M)[1:]
        label = "Action property" if failed == "Exact" else "Invariant"
        require(p.returncode and f"{label} {failed} is violated" in p.stdout and steps, p.stdout[-1600:])
        print(n, hold, fault, failed, *steps)
    else:
        require(not p.returncode and "No error has been found" in p.stdout, p.stdout[-1600:])
        print(n, hold, fault, next(s for s in reversed(p.stdout.splitlines()) if "distinct states found" in s))


if __name__ == "__main__":
    require(sha256(JAR.read_bytes()).hexdigest() == PIN, "pinned TLC")
    check()
    check(True)
    for edit, prop in (("late", "Eligible"), ("extra", "Exact"), ("strand", "Ready"),
                       ("mute", "Eligible"), ("leak", "Ledger"),
                       ("none", "NeverDeferred"), ("none", "AllCleared")):
        check(fault=edit, failed=prop)
