"""Match each observation to its policy and exact native executable."""
import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..active_return import timers
from ..parked_collect.check import grants
from ..report import require
from ..resident_entry import control
from ..room.eight.refund.parked import capture as credit
from ..shared_idle.replay import records
from ..worker_accept import wake
from ..worker_accept.replay import prefix
from .capture import identify, pins


def ordinary_waits(row, digest):
    # The label identifies the inherited guard, the digest the actual build.
    require((row["arm"], row["sha256"]) == ("handoff", digest), "control identity")
    require(type(row["stop_ns"]) is int and 0 < row["stop_ns"] < 1_000_000_000, "slow quiet stop")
    single, pair = row["waits"]
    require(len(single) == 1 and len(pair) == 2, "missing worker")
    control.waits.verify_waits(single[0], "guard")
    spans = [part for worker in pair for part in control.waits.releases(worker)]
    require(len(spans) >= 2 and sorted(part for part in spans if part) == [[8 << 20]],
            "ordinary full unmap")


def check(path, hashes):
    digest, hold = hashes["ordinary"], hashes["ordinary_hold"]
    observed, = records(path / "wake.jsonl")
    require(wake.check(observed, "narrow", hold) == prefix(), "Lean worker counts")
    expiry, = records(path / "timers.jsonl")
    timers.check(expiry, hold)
    grants(path, {"ordinary": digest})
    waiting, = records(path / "waits.jsonl")
    ordinary_waits(waiting, digest)
    cases = control.paused.CASES
    for row, case in zip(records(path / "trace.jsonl"), cases, strict=True):
        control.paused.check(row, "shipping", digest, case)


def capture(root, out):
    hashes = pins()
    identify(root, hashes)
    out.mkdir()
    app, hold = root / "ordinary", root / "ordinary_hold"
    with TemporaryDirectory() as tmp, (out / "wake.jsonl").open("x") as stream:
        print(json.dumps(wake.observe("narrow", hold, Path(tmp))), file=stream)
    with TemporaryDirectory() as tmp, (out / "timers.jsonl").open("x") as stream:
        print(json.dumps(timers.observe(hold, Path(tmp))), file=stream)
    with (out / "ordinary-credit.jsonl").open("x") as stream, redirect_stdout(stream):
        credit.capture("Rattle", app, False)
    # Reuse the guarded wait expectations and the shipping body
    # expectations. The digest identifies the candidate in both.
    stop = control.quiet_stop(app)
    logs = [control.waits.observe(app, n) for n in (1, 2)]
    row = dict(arm="handoff", sha256=hashes["ordinary"], stop_ns=stop, waits=logs)
    with (out / "waits.jsonl").open("x") as stream:
        print(json.dumps(row, separators=(",", ":")), file=stream)
    ordinary_waits(row, hashes["ordinary"])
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
