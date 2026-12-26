"""Keep old negative controls intact and check what each can still detect."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.library import idle_slots
from ... import check
from ...clock import probe
from ...run import listener, trial
from .. import waiter

POLL = ("CROWD_INTERVAL_NS: u64 = 100000000", "CROWD_INTERVAL_NS: u64 = 10000000")
FLOOR = ("MIN_IDLE_NS: u64 = 600000000", "MIN_IDLE_NS: u64 = 10000000")
_, old, new, expected = check.CONTROLS["blood"]["never announce"]
CASES = {"poll": [POLL], "poll-and-floor": [POLL, FLOOR], "never announce": [(old, new)]}


def observe(base, name, direct=False):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        probe.prepare(work, base)
        path = work / "src/blood/idle.blood"
        source = path.read_text()
        for before, after in CASES[name]:
            source = probe.change(source, before, after)
        path.write_text(source)
        binary = probe.compile_example(work)
        row = dict(change=name, sha256=sha256(binary.read_bytes()).hexdigest())
        if direct:
            # Check the missing response field on the client that must
            # make room, independently of whether an idle peer expires.
            row.update(expected="A did not announce close", observed=None)
            with listener(str(binary)) as (_, port):
                try:
                    waiter.exercise(port, None, {})
                except ValueError as error:
                    row["observed"] = str(error)
        elif name == "never announce":
            result = trial(str(binary), 16, 3, .05, 1)
            row.update(result=result, expected=expected, observed=check.violation("crowded", result))
        else:
            row.update(expected="idle connection retired early", observed=None)
            with listener(str(binary)) as (_, port):
                try:
                    seconds, age = idle_slots.started(port, 8, 0)
                    row.update(waiter_ms=seconds * 1000, idle_ms=age)
                except AssertionError as error:
                    if not str(error).startswith(row["expected"]):
                        raise
                    row.update(observed=row["expected"], detail=str(error))
        return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--direct", action="store_true", help="check the first handover reply")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    os.sched_setaffinity(0, {min(os.sched_getaffinity(0))})
    failed = False
    for name in (("never announce",) if args.direct else CASES):
        result = observe(args.work / "floor/plain", name, args.direct)
        print(json.dumps(result), flush=True)
        failed |= result["observed"] != result["expected"]
    raise SystemExit(int(failed))
