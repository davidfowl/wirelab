"""Check a complete six-process comparison and print each 128-slot result."""
import argparse
import json
import math
from pathlib import Path

from .run import ARMS


def observers(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    paired = [(a, o) for o in ("shared", "dedicated") for a in ARMS]
    plan = [(i, a, o, q) for i, (a, o) in enumerate(paired + paired[::-1]) for q in (1, 128)]
    fields = ("medianFrontHandlerUs", "medianFrontReplyUs", "medianAfterEntryUs", "medianLastHandlerUs")
    print("run arm observer queued front_entry_us front_reply_us after_entry_us last_entry_us")
    for row, expected in zip(rows, plan, strict=True):
        if (tuple(row[k] for k in ("run", "arm", "observer", "queued")) != expected
                or (row["slots"], row["warmups"], row["cycles"]) != (128, 5, 25)):
            raise ValueError("incomplete or reordered observer run")
        times = [row[k] for k in fields]
        if any(type(x) not in (float, int) or not math.isfinite(x) or x < 0 for x in times):
            raise ValueError("invalid observation")
        entry, reply, lag, last = times
        if entry > min(reply, last) or lag > reply:
            raise ValueError("inconsistent observer order")
        print(*expected, *times)


def replay(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    plan = [(i, arm, slots, queued)
            for i, arm in enumerate((*ARMS, *reversed(ARMS)))
            for slots in (3, 128) for queued in (0, 1, slots)]
    for row, expected in zip(rows, plan, strict=True):
        if (tuple(row[k] for k in ("run", "arm", "slots", "queued")) != expected
                or (row["warmups"], row["cycles"]) != (5, 25)):
            raise ValueError("incomplete or reordered run")
        times = [row["medianCallUs"], row["medianJoinedUs"]]
        if times[0] > times[1]:
            raise ValueError("return after shutdown")
        for field in ("medianLastHandlerUs", "medianFirstClientReplyUs"):
            if row["queued"]:
                if row[field] > times[1]:
                    raise ValueError("response after join")
                times.append(row[field])
            elif row[field] is not None:
                raise ValueError("response with no clients")
        if any(type(x) not in (float, int) or not math.isfinite(x) or x < 0 for x in
               (*times, row["processAllocatedBytes"], row["processCpuMs"])):
            raise ValueError("invalid cost")
    print("run arm queued call_us last_handler_us front_reply_us joined_us bytes/cycle cpu_ms/cycle")
    for r in rows:
        if r["slots"] == 128:
            print(r["run"], r["arm"], r["queued"], r["medianCallUs"], r["medianLastHandlerUs"],
                  r["medianFirstClientReplyUs"], r["medianJoinedUs"],
                  round(r["processAllocatedBytes"] / r["cycles"]), round(r["processCpuMs"] / r["cycles"], 3))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--observers", action="store_true")
    cli.add_argument("path", type=Path, nargs="?", default=Path(__file__).with_name("results.jsonl"))
    args = cli.parse_args()
    (observers if args.observers else replay)(args.path)
