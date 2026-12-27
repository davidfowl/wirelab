"""Compare two Rattle read windows with and without diagnostic counters."""
import argparse
from pathlib import Path
import subprocess
import sys

from ..report import require
from ..room.eight.refund.interval import listener
from ..room.eight.refund.parked import capture as credit

# Reverse both process order and framing order on repetition.
PLAN = (("first", "ordinary", False), ("first", "spare", True),
        ("repeat", "spare", False), ("repeat", "ordinary", True),
        ("trace", "ordinary", False), ("trace", "spare", True))


def capture(folder, binaries):
    pins = {name: credit.pins("Rattle", binary)[0] for name, binary in binaries.items()}
    require(len(set(pins.values())) == 4, "expected four distinct native builds")
    folder.mkdir()
    failed = False
    for phase, arm, reverse in PLAN:
        key = arm if phase != "trace" else f"trace_{arm}"
        path = folder / f"{phase}-{arm}"
        command = [sys.executable, "-B", "-m", listener.__name__, str(path),
                   "--capture", str(binaries[key]), "--sha256", pins[key]]
        if reverse:
            command.append("--reverse")
        print(path.name, flush=True)
        result = subprocess.run(command, stderr=subprocess.PIPE, text=True)
        print(result.stderr, end="", file=sys.stderr)
        require(result.returncode in (0, 1), "listener exited abnormally")
        # A Python exception may also exit 1. Require a complete, replayable series.
        listener.verify(path, pins[key], reverse)
        readings = []
        for line in result.stderr.splitlines():
            if line.startswith("slots "):
                readings.append(line + "\n")
            else:
                require(line == "Rattle soak SHA-256 " + pins[key], "unexpected diagnostic")
        require(bool(readings) == (phase == "trace"), "unexpected trace mode")
        if readings:
            (path / "slots.txt").write_text("".join(readings))
        (path / "status").write_text(f"{result.returncode}\n")
        failed |= result.returncode != 0
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    names = ("ordinary", "spare", "trace_ordinary", "trace_spare")
    for name in names:
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    raise SystemExit(capture(args.folder, {k: getattr(args, k) for k in names}))
