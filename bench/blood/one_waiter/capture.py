"""One fresh listener per point. Keep socket and handover outcomes separate."""
import argparse
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import process_time_ns
from unittest.mock import patch

from tests.server.admission.handover import check
from tests.server.admission.handover.window.watch.batch import run
from .build import ARMS, CHANGES, FAULTS

require = run.require


def points(reverse, wide=False):
    sizes = (24,) if wide else (8, 16)
    cases = [(slots, waiting, arm) for slots in sizes for waiting in (0, 1, 2) for arm in ARMS]
    return cases[::-1] if reverse else cases


def burst(binary, slots, waiting):
    # Sample process CPU at the same two points as the original server clock.
    cpu = []
    process_clock = run.process_clock

    def measured(pid):
        clock = process_clock(pid)

        def sample():
            cpu.append(process_time_ns())
            return clock()
        return sample

    with patch.object(run, "process_clock", measured):
        row = run.trial(binary, slots, waiting)
    begin, end = cpu
    return dict(row, client_ns=end-begin)


def handover(binary, change):
    rows = []
    trial = check.trial

    def record(program, **args):
        observed = trial(program, **args)
        rows.append(dict(workload=args, observed=observed))
        return observed

    # The historical listener chooses full-capacity arguments by language
    # in the path. Make this explicit and retain every successful phase.
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"blood"
        path.symlink_to(binary)
        with patch.object(check, "trial", record), redirect_stdout(StringIO()):
            try:
                result = check.fault(str(path), check.SLOTS["blood"], server="blood", change=change)
            except (OSError, AssertionError, ValueError) as error:
                return dict(rows=rows, error=str(error))
    return dict(rows=rows, result=result)


def capture(folder, mode):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and use CPUs 0,1")
    failed = False
    cases = ([(8, None, arm) for arm in ("refill", *FAULTS)] if mode == "handover"
             else points(mode.endswith("reverse"), mode.startswith("wide-")))
    for slots, waiting, arm in cases:
        binary = folder/arm
        digest = sha256(binary.read_bytes()).hexdigest()
        row = dict(arm=arm, slots=slots, waiting=waiting, sha256=digest)
        try:
            if waiting is None:
                change = FAULTS.get(arm)
                row.update(handover(binary, change))
                failed |= "error" in row or row.get("result") != (CHANGES[change][-1] if change else None)
            else:
                row.update(burst(binary, slots, waiting))
                failed |= (row["closed"] != list(range(waiting)) or row["reused"] != slots or
                           any(c-a >= run.WINDOW for a, _, c in row["stamps"]))
        except (OSError, AssertionError, ValueError) as error:
            row["error"] = f"{type(error).__name__}: {error}"
            failed = True
        print(json.dumps(row, separators=(",", ":")), flush=True)
        require(sha256(binary.read_bytes()).hexdigest() == digest, "changed listener")
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("mode", choices=("first", "reverse", "wide-first", "wide-reverse", "handover"))
    args = parser.parse_args()
    sys.exit(capture(args.folder.resolve(), args.mode))
