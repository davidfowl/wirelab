"""Run the original two ordinary reuse checks at a fixed aggregate limit."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path

from tests.server.admission.handover.window.watch import replay as original, run
from tests.server.admission.handover.window.watch.batch import controls
from . import public, vacancy_gate
from ..gates import require

PIN = vacancy_gate.ARMED_MOVE
BUILDS = {"armed": PIN, "single": vacancy_gate.ONE_BUFFER, "fixed": vacancy_gate.FIXED_MAIN,
          "quiet": vacancy_gate.IDLE_GUARD}


def order(reverse, policy="armed"):
    for watches in ("4", "2", "1") if reverse else ("1", "2", "4"):
        for block, case, name in controls.schedule(policy):
            if block == int(reverse) and case in ("crowded", "cost"):
                yield watches, (block, case, name)


def sample(app, binary, watches, point):
    block, case, name = point
    os.sched_setaffinity(0, {0})
    try:
        row = run.execute(app, block, case, name)
    except (AssertionError, OSError, ValueError, RuntimeError) as error:
        row = dict(failure=repr(error))
    row.update(block=block, case=case, policy=name, sha256=sha256(binary.read_bytes()).hexdigest(),
               watches=watches, slots=8)
    return row


def capture(path, binary, reverse, policy="armed"):
    affinity = os.sched_getaffinity(0)
    with public.hosts(binary.resolve(), BUILDS[policy]) as apps, path.open("x") as stream:
        try:
            for watches, point in order(reverse, policy):
                row = sample(apps[watches], binary, watches, point)
                print(json.dumps(row), file=stream, flush=True)
                print(watches, row["case"], row.get("failure", row.get("error")), flush=True)
        finally:
            os.sched_setaffinity(0, affinity)


def audit(row, watches, point, pins):
    require("failure" not in row and row["slots"] == 8 and row["watches"] == watches,
            "capacity, watch order or incomplete case")
    original.check_run(row, point, pins)
    case = row["case"]
    failed = not run.passed(case, row) or row["cut"] != 0
    total = sum(row["done"]) if case == "cost" else row["batches"]
    print(watches, row["policy"], case, total, row["lost"], row["noticed"], row["lost_new"],
          row.get("error"), round(row["server_ns"] / 1e6, 3), round(row["client_ns"] / 1e6, 3))
    return failed


def replay(path, reverse=False, policy="armed"):
    failed = False
    with path.open() as stream:
        for line, (watches, point) in zip(stream, order(reverse, policy), strict=True):
            row = json.loads(line)
            failed |= audit(row, watches, point, {policy: BUILDS[policy]})
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--policy", choices=BUILDS, default="armed")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture, args.reverse, args.policy)
    raise SystemExit(replay(args.path, args.reverse, args.policy))
