"""Compare the two idle policies on the last available worker."""
import argparse
import json
from pathlib import Path
import tempfile

from ..idle_return import parked, trace, wake
from ..report import require
from ..room.eight.refund.parked import capture as credit
from .compare import HERE, PINS

ARMS = ("idle", "guard")


def verify_waits(events, arm):
    spans = trace.check(events, True, expect_reclaim=arm == "idle")
    if arm == "guard":
        require(spans == [[], []], "last worker unmapped storage")
    return spans


def capture(folder, apps):
    folder.mkdir()
    pins = {k: credit.pins("Rattle", app)[0] for k, app in apps.items()}
    require(len(set(pins.values())) == 2, "same binary")
    with (folder / "waits.jsonl").open("x") as output:
        for arm, app in apps.items():
            with tempfile.TemporaryDirectory() as tmp:
                trace.record(app, Path(tmp))
                events = trace.worker_events(Path(tmp))
            verify_waits(events, arm)
            output.write(json.dumps(dict(arm=arm, pin=pins[arm], events=events)) + "\n")
    with (folder / "parked.jsonl").open("x") as output:
        for first in credit.SIZES:
            result = parked.trial(apps["guard"], first)
            parked.check(result, first, pins["guard"])
            output.write(json.dumps(result) + "\n")
    for arm, app in apps.items():
        require(credit.pins("Rattle", app) == [pins[arm]], "changed build")
    # Untraced, using a fresh process for every case.
    with (folder / "wake.jsonl").open("x") as output:
        wake.capture(apps, ARMS, output=output)


def verify(folder):
    pinned = folder.resolve() == (HERE / "single").resolve()
    pins = {}
    with (folder / "waits.jsonl").open() as source:
        for arm, line in zip(ARMS, source, strict=True):
            row = json.loads(line)
            require(row["arm"] == arm, "arm order")
            pins[arm] = row["pin"]
            if pinned:
                require(row["pin"] == PINS[arm], "wrong native binary")
            verify_waits(row["events"], arm)
    with (folder / "parked.jsonl").open() as source:
        for first, line in zip(credit.SIZES, source, strict=True):
            parked.check(json.loads(line), first, pins["guard"])
    with (folder / "wake.jsonl").open() as source:
        return list(wake.verify(map(json.loads, source), pins, ARMS))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE / "single")
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("IDLE", "GUARD"))
    args = parser.parse_args()
    if args.capture:
        capture(args.folder, dict(zip(ARMS, args.capture, strict=True)))
    for result in verify(args.folder):
        print(*(f"{k}={v}" for k, v in result.items()))
