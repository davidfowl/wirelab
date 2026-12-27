"""Compare watcher progress and keep every §665 client verdict."""
from collections import defaultdict
from pathlib import Path
from statistics import median
import sys
from unittest.mock import patch

from ..drain_events import replay as old
from ..drain_events.replay import MS, previous, require, rows, key, one
from .build import ARMS
from .capture import INLINE, schedule

HERE = Path(__file__).parent
PINS = {arm: digest for digest, arm in (line.split() for line in (HERE/"hashes").read_text().splitlines())}
require(set(PINS) == set(ARMS), "build list")
PINS.update(old.PINS)


def refills(events, inline):
    # These captures have one vacancy at a time except where the cutoff
    # releases a second worker first. Never pair a pop before a vacancy
    # with a later departure. Do not infer worker order from file order.
    chain = [e for e in events if e[0] in "DRAIGKPJ"]
    samples = defaultdict(list)
    joined = {}
    drain_clock = None
    held = stop = skips = 0
    for i, e in enumerate(chain):
        tag = e[0]
        if tag == "J":
            require(key(e) not in joined, "duplicate owner")
            joined[key(e)] = e[-1]
            held, stop = e[3]+1, e[4]
        elif tag == "P":
            require(joined[key(e)] <= e[-1], "join after pop")
            held -= 1
        elif tag in ("I", "K"):
            require(inline and all(type(n) is int for n in e[1:]), "unexpected inline event")
            if tag == "I":
                _, count, before, now, retry, cutoff, prior, nxt, filled = e
                require(held == count > 0 and stop == cutoff and retry <= before < cutoff,
                        "retry window or held count")
                a = chain[i-1]
                require(filled == 1 and a[0] == "A" and a[3] >= 8 and
                        before <= a[4] <= a[2] <= now, "inline admission")
                # These 55 fills have no competing timer transition.
                require(before == drain_clock, "different clock sample")
                require(now < nxt == min(prior, a[2]+10000*MS), "header deadline")
                require([x[0] for x in chain[i+1:i+4]] == ["G", "K", "P"], "dispatch sequence")
            else:
                _, at = e
                grant, pop = chain[i-1], chain[i+1]
                require(i >= 2 and chain[i-2][0] == "I" and grant[0] == "G" and
                        grant[1] == chain[i-2][3] and grant[6] == 1 and
                        pop[0] == "P" and pop[4] == 1 and grant[1] <= at <= pop[-1],
                        "skip without fresh grant")
                skips += 1
        elif tag == "D":
            drain_clock = e[4]
            after = e[-1]
            end = next((n for n in range(i+1, len(chain)) if chain[n][0] in "DR"), len(chain))
            turn = chain[i+1:end]
            a = one([x for x in turn if x[0] == "A"])
            require(e[1] == a[1] and after <= a[4], "vacancy")
            worker = one([x for x in events if x[0] == "W" and key(x) == key(a)])
            samples["vacancy to accept"].append(a[2]-after)
            samples["accept to worker"].append(worker[-1]-a[2])
            samples["vacancy to worker"].append(worker[-1]-after)
            granted = [x for x in turn if x[0] == "P" and x[4]]
            if inline and held:
                require(sum(x[0] == "I" for x in turn) == 1, "missing refill")
            if granted:
                p = one(granted)
                visit = one([x for x in events if x[0] == "V" and key(x) == key(p) and x[3] == 2])
                require(a[2] <= p[-1] <= visit[-1], "dispatch interval")
                samples["vacancy to pop"].append(p[-1]-after)
                samples["pop to returning worker"].append(visit[-1]-p[-1])
                samples["vacancy to returning worker"].append(visit[-1]-after)
    require(bool(skips) == inline, "missing direct dispatch")
    return samples


def trial(row, arm, delay):
    with patch.dict(old.PINS, PINS):
        if "events" not in row:
            return old.trial(row, arm, delay)
        events = row["events"]
        projected = dict(row, events=[e for e in events if e[0] not in ("I", "K")])
        missed = arm.endswith("_delay") and not any(e[0] == "S" for e in events)
        if missed:
            # The intervention never fired. Validate the client and binary
            # unchanged, then check the unstalled history as a negative only.
            with patch.dict(previous.PINS, PINS):
                result = previous.evaluate(row, (arm, delay, False), True)
            require(not result["passed"] and sum(e[0] == "J" for e in events) == 6 and
                    sum(e[0] == "R" for e in events) == 1, "lost stall")
            old.budget.receipts(projected)
            result["timeline"] = old.verify(dict(projected, arm=arm.removesuffix("_delay")))
        else:
            result = old.trial(projected, arm, delay)
        result["missed"] = missed
        result["samples"] = refills(events, arm.startswith(INLINE))
        return result


def replay(path=HERE):
    failures = []
    groups = defaultdict(list)
    for mode in ("events", "backwards"):
        for row, (arm, delay) in zip(rows(path/(mode+".jsonl")), schedule(mode == "backwards"), strict=True):
            result = trial(row, arm, delay)
            if not result["passed"]:
                failures.append((mode, arm, delay))
            if "timeline" in result:
                times, gap, expired, retired = result["timeline"]
                print(mode, arm, delay, "last admit/receipt lower bound/verified ms",
                      [round(t/MS, 3) for t in times[-1]], "worker gap ns", gap,
                      "cutoff", expired, "retired newcomers", retired, "missed stall", result["missed"])
            group = arm + (" (missed stall)" if result.get("missed") else "")
            groups[group].append(result)
    for group, results in groups.items():
        previous.summarize(group, results)
        if "samples" in results[0]:
            for label in results[0]["samples"]:
                data = [v for r in results for v in r["samples"][label]]
                print(label, len(data), "median/max us", median(data)/1000, max(data)/1000)
            if "cost" in results[0]:
                server, client, before, after = map(median, zip(*(r["cost"] for r in results), strict=True))
                print("median CPU server/client ms, PSS KiB", server/MS, client/MS, before, after)
    with patch.dict(previous.PINS, PINS):
        failures += previous.bursts(path, INLINE, [(x, x, False) for x in ("first", "reverse")])
        failures += previous.check_controls(path, INLINE)
    return failures


if __name__ == "__main__":
    failed = replay(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for case in failed:
        print("FAIL", *case)
    sys.exit(int(bool(failed)))
