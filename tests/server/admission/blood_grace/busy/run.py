"""Compare the stock and ranked Blood listeners with the unchanged #195 driver."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile

from tests.library import idle_slots
from ...blood_busy.run import HOLD_MS, SLOTS, launch

ARMS = ("stock", "ranked")
REPEATS = 4


def schedule():
    cells = [(apart, split, logged) for apart in (True, False)
             for split in (False, True) for logged in (False, True)]
    for repeat in range(1, REPEATS + 1):
        for apart, split, logged in cells if repeat % 2 else reversed(cells):
            for arm in ARMS if repeat % 2 else reversed(ARMS):
                yield dict(repeat=repeat, apart=apart, split=split, logged=logged, hold_ms=0, arm=arm)
    for split in (False, True):
        for arm in ARMS:
            yield dict(repeat=0, apart=True, split=split, logged=True, hold_ms=HOLD_MS, arm=arm)


def label(arm, logged):
    return arm + ("-logged" if logged else "-plain")


def digest(app):
    return hashlib.sha256(app.read_bytes()).hexdigest()


def capture(output, cpus):
    from .build import build
    original = os.sched_getaffinity(0)
    if not (len(set(cpus)) == 2 and set(cpus) <= original):
        raise ValueError("need two distinct available CPUs")
    if output.resolve().is_relative_to(Path(__file__).resolve().parents[5]):
        raise ValueError("write raw logs outside the repository")
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        apps = {label(a, log): build(work / label(a, log), a, log) for a in ARMS for log in (False, True)}
        builds = {key: digest(app) for key, app in apps.items()}
        if len(set(builds.values())) != 4:
            raise ValueError("expected four distinct binaries")
        with output.open("x") as stream:
            header = dict(cpus=cpus, builds=builds, slots=SLOTS, rounds=idle_slots.BUSY_ROUNDS,
                          pause_ms=idle_slots.BUSY_PAUSE_MS)
            print(json.dumps(header), file=stream, flush=True)
            try:
                os.sched_setaffinity(0, {cpus[0]})
                for i, row in enumerate(schedule(), 1):
                    app = apps[label(row["arm"], row["logged"])]
                    row["binary"] = digest(app)
                    try:
                        launch(app, cpus[int(row["apart"])], row, work / str(i))
                    except BaseException as exc:
                        row["aborted"] = repr(exc)
                        raise
                    finally:
                        print(json.dumps(row), file=stream, flush=True)
                    print(i, row["arm"], row["logged"], row["split"],
                          sum(len(c["replies"]) for c in row["clients"]), flush=True)
            finally:
                os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cpus", type=int, nargs=2, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("wire validation requires assertions")
    capture(args.output, args.cpus)
