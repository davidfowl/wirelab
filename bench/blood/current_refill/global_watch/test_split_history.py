"""Audit preserved split results. A passing audit keeps the failed gates failed."""
from collections import Counter
import gzip
import json
from pathlib import Path
import subprocess
import unittest

from . import public, vacancy_gate, worker_pressure
from .. import dispatch

HERE = Path(__file__).parent
PINS = {
    "example": public.PIN, "paced": public.PACED, "aligned": public.ALIGNED,
    "date": public.CALENDAR, "prefix": public.PARTIAL, "pressure": public.PRESSURE,
    "worker_pressure": worker_pressure.WORKER, "quiet": public.QUIET,
    "vacancy": vacancy_gate.PIN, "recheck": vacancy_gate.RECHECK,
}


def timing(first, closed):
    if first >= dispatch.LIMIT:
        return "late attempt"
    if closed >= dispatch.LIMIT:
        return "late closing reply"
    return "timely closing reply"


def earlier(peer, start):
    """Remove one cost at a time, preserving the same owner's other intervals."""
    attempts = peer["sends"][1:]
    elapsed = attempts[-1] - start
    lead = start - attempts[0]
    send = reply = excess = rest = longest = 0
    for attempt, sent, checked, (before, after), following in zip(
            attempts[:-1], peer["sent"][:-1], peer["verified"][:-1],
            peer["sleep"][:-1], attempts[1:], strict=True):
        if not (attempt <= sent <= checked <= before <= after <= following):
            raise ValueError("overlapping intervals")
        send += sent - attempt
        reply += checked - sent
        longest = max(longest, checked - attempt)
        excess += after - before - 30 * dispatch.MS
        rest += before - checked + following - after
    return (elapsed, lead, excess, rest, send, reply, longest,
            elapsed - send - reply, elapsed - excess, elapsed - longest, elapsed - reply)


class History(unittest.TestCase):
    def test_strict_boundary(self):
        end = dispatch.LIMIT
        self.assertEqual(timing(end, end + 1), "late attempt")
        self.assertEqual(timing(end - 1, end), "late closing reply")
        self.assertEqual(timing(end - 2, end - 1), "timely closing reply")

    def test_overlap(self):
        # A reply checked after sleep starts cannot be charged to both.
        peer = dict(sends=[0, 1, 50], sent=[2, 51], verified=[5, 52], sleep=[(4, 49), (52, 99)])
        with self.assertRaisesRegex(ValueError, "overlapping"):
            earlier(peer, 0)

    def test_all_orders(self):
        results = Counter()
        close_counts = Counter()
        evidence = []
        late = Counter()
        for arm, pin in PINS.items():
            # Paced has only a forward capture. Require both orders elsewhere.
            for reverse in ((False,) if arm == "paced" else (False, True)):
                path = HERE / (arm + "-split" + ("-reverse" if reverse else "") + ".jsonl.gz")
                with self.subTest(path=path.name), gzip.open(path, "rt") as stream:
                    plan = dispatch.order(reverse, public.pins(pin))
                    for line, (name, traced) in zip(stream, plan, strict=True):
                        row = json.loads(line)
                        self.assertEqual((row["name"], row["sha256"], "trace" in row), (name, pin, traced))
                        elapsed = round(row["waiter_ms"] * dispatch.MS)
                        self.assertIs(row["passed"], elapsed < dispatch.LIMIT)
                        if not traced:
                            results["plain pass" if row["passed"] else "plain miss"] += 1
                            continue
                        trace = row["trace"]
                        parts = dispatch.path(trace)
                        self.assertEqual(parts["elapsed"], elapsed)
                        if row["passed"]:
                            results["traced pass"] += 1
                            continue
                        start = trace["waiter"]["start"]
                        first = elapsed - parts["tail"]
                        closing = [c["verified"][-1] - start for c in trace["clients"] if c.get("announced")]
                        self.assertTrue(closing)
                        self.assertGreaterEqual(min(closing), first)
                        results[timing(first, min(closing))] += 1
                        if first >= dispatch.LIMIT:
                            owners = [earlier(c, start) for c in trace["clients"]]
                            self.assertEqual(min(o[0] for o in owners), first)
                            evidence.extend(",".join(map(str, o)) for o in owners)
                            for label, column in zip(("exchanges", "overruns", "longest", "replies"),
                                                     range(7, 11), strict=True):
                                # The earliest owner can change in every column.
                                late[label] += min(o[column] for o in owners) >= dispatch.LIMIT
                        else:
                            close_counts[len(closing)] += 1
                            print(path.name, name, "attempt ns", first,
                                  "verified close ns", sorted(closing), "waiter ns", elapsed)
        subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "Earlier.lean", *evidence], check=True)
        self.assertEqual(late, {"exchanges": 10, "overruns": 17, "longest": 28, "replies": 15})
        self.assertEqual(close_counts, {1: 4, 2: 2, 3: 1})
        self.assertEqual(results, Counter({"plain pass": 59, "plain miss": 55, "traced pass": 68,
                                           "late attempt": 39, "late closing reply": 4, "timely closing reply": 3}))
