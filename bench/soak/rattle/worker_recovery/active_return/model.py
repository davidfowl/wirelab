"""Exercise the pending return on top of the existing activation model."""
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..idle_return.model.check import JAR, PIN


def check(hold=False, fault="none", failed=None):
    here = Path(__file__).parent
    with TemporaryDirectory() as root:
        shutil.copy(here.parent / "activation" / "Gate.tla", root)
        shutil.copy(here / "Active.tla", root)
        extra = " AllCleared" if failed == "AllCleared" else ""
        Path(root, "Active.cfg").write_text(f"""SPECIFICATION Run
CONSTANTS N = 3 Hold = {str(hold).upper()} Fault = "{fault}"
INVARIANTS Ledger Enabled Ready{extra}
PROPERTY Progress
""")
        p = subprocess.run(
            ["java", "-Xmx192m", "-XX:ActiveProcessorCount=1", "-XX:TieredStopAtLevel=1",
             "-cp", str(JAR), "tlc2.TLC", "-workers", "1", "-fp", "0", "-seed", "1", "Active"],
            cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    if failed:
        steps = re.findall(r"^State \d+: <(\w+)", p.stdout, re.M)[1:]
        if not p.returncode or f"Invariant {failed} is violated" not in p.stdout or not steps:
            raise ValueError(p.stdout[-2500:])
        print(hold, fault, failed, *steps)
    elif p.returncode or "No error has been found" not in p.stdout:
        raise ValueError(p.stdout[-2500:])
    else:
        print(hold, fault, next(s for s in reversed(p.stdout.splitlines()) if "distinct states found" in s))


if __name__ == "__main__":
    if sha256(JAR.read_bytes()).hexdigest() != PIN:
        raise ValueError("expected pinned TLC")
    check()
    check(True)
    check(fault="strand", failed="Ready")
    check(fault="late", failed="Enabled")
    check(fault="mute", failed="Enabled")
    check(fault="leak", failed="Ledger")
    check(failed="AllCleared")
