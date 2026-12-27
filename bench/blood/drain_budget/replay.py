"""Apply §656 unchanged. Only the verified response decides the admission deadline."""
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ..drain_dispatch import replay as previous
from ..drain_dispatch.replay import MS, require, rows, run
from .capture import order
from .narrow import cases

HERE = Path(__file__).parent
FIFO = "6b136fb062931d93afeab93470e4419412f0033028f06a3c4d960de1e9cb017f"


def receipts(row):
    """Signed time left at first byte and at verification, in nanoseconds."""
    require(len(row["pss"]) == 2 and min(*row["pss"], row["server_ns"], row["client_ns"]) > 0,
            "cost")
    owners = [r[1:4] for r in row["returns"]]
    samples = []
    for trip, bounds in zip(owners + row["requests"], row["stamps"], strict=True):
        before, sent, verified = trip
        lo, hi, peek = bounds
        require(all(type(t) is int for t in bounds) and lo <= hi and before <= hi
                and lo <= peek and sent <= peek <= verified, "first byte clock")
        # sendall can return after the kernel received a reply.
        deadline = before + run.WINDOW
        samples.append((deadline - hi, deadline - lo, deadline - verified))
    return samples


def independent(row, case, measured):
    arm, delay = case
    with patch.dict(previous.PINS, fifo=FIFO):
        result = previous.evaluate(row, (arm, delay, False), True)
    require(("stamps" in row) == measured, "capture mode")
    if measured:
        result["receipts"] = receipts(row)
    return result


def compare(path, mode):
    measured = mode == "clock"
    failures = []
    groups = {"ack": [], "fifo": []}
    for reverse in (False, True):
        name = mode + ("_reverse" if reverse else "")
        for row, case in zip(rows(path/(name + ".jsonl")), order(reverse), strict=True):
            result = independent(row, case, measured)
            groups[case[0]].append((row, result))
            if not result["passed"]:
                failures.append((name, *case))
            # A negative margin means late. Zero also fails the strict target.
            margins = [round((run.WINDOW - t)/MS, 3) for t in result["arrival"]]
            print(name, *case, "arrival margins ms", margins,
                  "owners by verified reply", sorted(range(1, 9), key=lambda i: row["returns"][i-1][3]))
    for arm, pairs in groups.items():
        previous.summarize((mode, arm), [r for _, r in pairs])
        if measured:
            arrivals = [t for _, r in pairs for t in r["receipts"][8:]]
            print("arrival first byte already late", sum(hi <= 0 for lo, hi, end in arrivals),
                  "uncertain", sum(lo <= 0 < hi for lo, hi, end in arrivals),
                  "late only at verification", sum(end <= 0 < lo for lo, hi, end in arrivals),
                  "largest first byte to verified ms", round(max(hi-end for _, hi, end in arrivals)/MS, 3))
            print("median server/client CPU ms, PSS KiB before/after",
                  *(round(median(row[k] for row, _ in pairs)/MS, 2) for k in ("server_ns", "client_ns")),
                  *(median(row["pss"][i] for row, _ in pairs) for i in (0, 1)))
    return failures


def replay(path=HERE):
    failures = compare(path, "plain") + compare(path, "clock")
    with patch.dict(previous.PINS, fifo=FIFO):
        failures += previous.bursts(path, "fifo", [(x, x, False) for x in ("first", "reverse")])
        failures += previous.check_controls(path, "fifo")
    with patch.dict(previous.queue.PINS, {**previous.PINS, "fifo": FIFO}):
        for i, (row, point) in enumerate(zip(rows(path/"narrow.jsonl"), cases(), strict=True)):
            problems = previous.queue.check(row, point)
            if problems:
                failures.append(("narrow", i, point, problems))
            before, _, lo, hi, _, verified = row["stamps"][-1]
            print("narrow", *point, "eighth first byte range and verified ms",
                  *(round((t-before)/MS, 3) for t in (lo, hi, verified)))
    return failures


if __name__ == "__main__":
    missed = replay(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for item in missed:
        print("FAIL", *item)
    sys.exit(int(bool(missed)))
