"""Match each observation to its policy and exact native executable."""
import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..active_return import timers
from ..parked_collect.check import grants
from ..resident_entry import control
from ..room.eight.refund.parked import capture as credit
from ..shared_idle.replay import records
from ..ordinary_body.controls import ordinary_waits
from .capture import identify, pins


def check(path, hashes):
    digest, hold = hashes["guarded"], hashes["hold"]
    expiry, = records(path / "timers.jsonl")
    timers.check(expiry, hold)
    grants(path, {"guarded": digest})
    waiting, = records(path / "waits.jsonl")
    ordinary_waits(waiting, digest)
    cases = control.paused.CASES
    for row, case in zip(records(path / "trace.jsonl"), cases, strict=True):
        control.paused.check(row, "shipping", digest, case)


def capture(root, out):
    hashes = pins()
    identify(root, hashes)
    out.mkdir()
    app, hold = root / "guarded", root / "hold"
    with TemporaryDirectory() as tmp, (out / "timers.jsonl").open("x") as stream:
        print(json.dumps(timers.observe(hold, Path(tmp))), file=stream)
    with (out / "guarded-credit.jsonl").open("x") as stream, redirect_stdout(stream):
        credit.capture("Rattle", app, False)
    # Reuse the guarded wait expectations and the shipping body
    # expectations. The digest identifies the candidate in both.
    stop = control.quiet_stop(app)
    logs = [control.waits.observe(app, n) for n in (1, 2)]
    row = dict(arm="handoff", sha256=hashes["guarded"], stop_ns=stop, waits=logs)
    with (out / "waits.jsonl").open("x") as stream:
        print(json.dumps(row, separators=(",", ":")), file=stream)
    ordinary_waits(row, hashes["guarded"])
    with (out / "trace.jsonl").open("x") as stream, redirect_stdout(stream):
        control.capture(app, "shipping", True)
    identify(root, hashes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    capture(args.root.resolve(), args.dest)
    check(args.dest, pins())
