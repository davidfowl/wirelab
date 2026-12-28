"""Return before or after wake, quiet, pending handoff and single waiter."""
from argparse import ArgumentParser
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path

from . import check_window as checks
from .edge import PINS
from .notice import RENEW
from .switch_build import PLAIN
from .window import observe, require


def order(reverse, pins=PINS):
    primary = next(iter(pins))
    items = [(arm, case) for case in ("quiet", "planned", "paused", "return")
             for arm in pins] + [(primary, "alone"), (primary, "crowded")]
    return items[::-1] if reverse else items


def capture(folder, file, reverse, pins=PINS):
    cpus = {0, 1}
    require(__debug__ and os.sched_getaffinity(0) == cpus, "use CPUs 0 and 1")
    with gzip.open(file, "xt") as stream:
        for arm, case in order(reverse, pins):
            os.sched_setaffinity(0, cpus)
            app = folder/arm
            digest = sha256(app.read_bytes()).hexdigest()
            require(digest == pins[arm], "wrong listener")
            row = dict(arm=arm, case=case, sha256=digest)
            try:
                row.update(observe(app, case))
            except (AssertionError, ValueError, OSError) as error:
                row.update(passed=False, failure=repr(error))
            require(sha256(app.read_bytes()).hexdigest() == digest, "changed listener")
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)


def verify(row, arm, case, pins=PINS):
    require((row["arm"], row["case"], row["sha256"]) == (arm, case, pins[arm]), "wrong run")
    require("failure" not in row, "interrupted")
    if case == "alone":
        checks.original.sockets(row, 8, 1)
        require(row["closed"] == [0] and row["reused"] == 8 and row["passed"], "single")
    elif case == "crowded":
        checks.crowded(row)
        require(row["passed"], "crowded")
    else:
        checks.replay.clients(row)
        require((row["delay_ms"], row.get("hold_ms", 0)) ==
                checks.replay.WAVES.get(case, (0, 0)), "changed schedule")
        if case == "paused":
            checks.replay.ordered([row["target_ns"], row["awake_ns"], row["awake_ns"] + 600_000_000,
                                   row["reuse_send_ns"]])
        require(row["passed"] == (row["waiter_ok"] and "reuse_error" not in row), "verdict")


def replay(file, reverse, pins=PINS):
    failed = False
    with gzip.open(file, "rt") as stream:
        for line, (arm, case) in zip(stream, order(reverse, pins), strict=True):
            row = json.loads(line)
            print(arm, case, row.get("duration_ms"), row.get("reuse_error"), row.get("failure"), row["passed"])
            verify(row, arm, case, pins)
            failed |= not row["passed"]
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    select = parser.add_mutually_exclusive_group()
    select.add_argument("--renew", action="store_true")
    select.add_argument("--stable", action="store_true")
    args = parser.parse_args()
    pins = PLAIN if args.stable else RENEW if args.renew else PINS
    if args.capture:
        capture(args.capture.resolve(), args.file, args.reverse, pins)
    raise SystemExit(replay(args.file, args.reverse, pins))
