"""Run from the repository root with python tests/models/duplex_response.py ../scratch/tla2tools.jar.

TLC checks one server exchange and its permission to reuse. Replay the wait,
EOF and cancellation schedules with tests/server/duplex. A model transition
covers a complete framing unit rather than an individual socket operation.
"""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TLC = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def check(jar, fault, failure=None, *, omit=None):
    config = (ROOT / "tla/DuplexResponse.cfg").read_text().replace('"none"', f'"{fault}"')
    if omit:
        if config.count(" " + omit) != 1:
            raise ValueError(f"Expected one {omit} invariant")
        config = config.replace(" " + omit, "")
    with tempfile.TemporaryDirectory() as work:
        shutil.copy(ROOT / "tla/DuplexResponse.tla", work)
        (Path(work) / "DuplexResponse.cfg").write_text(config)
        run = subprocess.run(["java", f"-Djava.io.tmpdir={work}", "-XX:+UseParallelGC", "-Xmx192m", "-cp", str(jar),
                              "tlc2.TLC", "-workers", "1", "-seed", "1", "DuplexResponse"],
                             cwd=work, text=True, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, timeout=90)
    expected = failure or "No error has been found"
    if (run.returncode == 0) != (failure is None) or expected not in run.stdout:
        raise RuntimeError(run.stdout)
    # Check that the deadlock is the intended client/server wait, and the
    # premature terminal chunk precedes the *request* trailer terminator.
    last = dict(re.findall(r"(\w+) = (.+)", run.stdout.split("State ")[-1]))
    witness = {
        "head": {"mode": '"head"', "flushed": "1", "seen": "0", "sent": "0"},
        "chunk": {"flushed": "2", "seen": "1", "sent": "1", "read": "1"},
        "zero": {"last": "5", "read": "3", "written": "3"},
        "ignore": {"producer": '"failed"', "written": "3"},
        "reuse": {"closing": "TRUE", "outcome": '"reuse"'},
    }.get(fault, {})
    if any(last.get(k) != value for k, value in witness.items()):
        raise RuntimeError("Unexpected counterexample\n" + run.stdout)
    states = next(line for line in reversed(run.stdout.splitlines()) if "distinct states found" in line)
    print(fault, "without " + omit if omit else "full", expected, states, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jar", type=Path)
    jar = parser.parse_args().jar.resolve()
    if hashlib.sha256(jar.read_bytes()).hexdigest() != TLC:
        raise ValueError("Use the TLC build pinned in scripts/setup-toolchains.sh")
    check(jar, "none")
    for fault in ("head", "chunk"):
        check(jar, fault, "Deadlock reached")
    for fault, invariant in [("zero", "Boundary"), ("ignore", "Success"),
                             ("reuse", "Persistence"), ("unjoined", "Ownership")]:
        check(jar, fault, f"Invariant {invariant} is violated")
    # Correct bytes and progress cannot establish return of both handles.
    check(jar, "unjoined", omit="Ownership")
