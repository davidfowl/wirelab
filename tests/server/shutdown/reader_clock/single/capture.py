"""Bracket the portable expiry verdict with .NET and observer clocks (#337)."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from tests.server.admission.probe import ROOT, instrument
from tests.server.shutdown.writer import shutdown
from ..build import build
from ..grace.build import complete_adapter

MODES = ("normal", "before", "after", "timer")


def prepare(library, app):
    complete_adapter(library, app)
    shutil.copy(ROOT / "Directory.Build.props", library.parents[1])
    # Delay only the shared timer, after entry and before actual delivery.
    instrument(library / "Http11/Clock.cs", [
        ("WIRELAB_HOLD_FIRST", "WIRELAB_HOLD_GRACE"),
        ("if (id == 1 && delay != 0)", "if (ReferenceEquals(this, Grace) && delay != 0)"),
        ("armed = Grace.Armed,", "armed = Grace.Armed, fired = Volatile.Read(ref Grace.fired),"),
    ])


def order():
    for phase in ("read", "trailers"):
        yield from ((phase, mode) for mode in (MODES if phase == "read" else reversed(MODES)))


def trial(dll, path, phase, mode):
    result, check = shutdown.read_result, shutdown.check_read_report
    row = dict(phase=phase, mode=mode)
    host = None

    def receive(proc, sock, kind, failed):
        nonlocal host
        host = proc
        if mode == "before":
            time.sleep(.5)
        row["reading"] = time.monotonic_ns()
        result(proc, sock, kind, failed)
        row["received"] = time.monotonic_ns()
        if mode == "after":
            time.sleep(.5)

    def sample(start, draining, waiting, observed, grace):
        row.update(stop=round(start * 1e9), draining=round((start + draining) * 1e9),
                   waiting=round(waiting * 1e9), checked=round(observed * 1e9), grace=grace)
        try:
            check(start, draining, waiting, observed, grace)
        except shutdown.LateReadReport:
            # The verdict is final. Let the adapter flush its trace before
            # the child context kills it. Never change the original error.
            try:
                line = shutdown.control_line(host, "diagnostic stop", deadline=start + grace / 1000 + shutdown.STOP_SLACK)
                row["stopped"] = time.monotonic_ns()
                row["timed_out"] = line == b"stopped TimedOut 0"
            except (ValueError, OSError):
                row["timed_out"] = False
            raise

    env = dict(WIRELAB_DUMP="1", WIRELAB_READER_TRACE=str(path),
               WIRELAB_HOLD_GRACE=str(int(mode == "timer")))
    case = dict(id=f"shutdown.{phase}.expire", phase=phase, expire=True)
    with (patch.dict(os.environ, env), patch.object(shutdown, "read_result", receive),
          patch.object(shutdown, "check_read_report", sample)):
        row["verdict"], = shutdown.observe_cases([case], ["dotnet", str(dll), "--shutdown"], 0)
    try:
        row["host"] = json.loads(path.read_text())
    except (OSError, ValueError):
        row["host"] = None
    return row


def capture(target):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        dll = build(work, before_build=prepare)
        hashes = {name: sha256((dll.parent / name).read_bytes()).hexdigest()
                  for name in ("Http11.dll", "Checks.dll")}
        with target.open("x") as out:
            for i, (phase, mode) in enumerate(order()):
                row = trial(dll, work / f"trace{i}", phase, mode)
                print(json.dumps(dict(row, hashes=hashes), separators=(",", ":")), file=out, flush=True)
                print(phase, mode, row["verdict"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    capture(parser.parse_args().target.resolve())
