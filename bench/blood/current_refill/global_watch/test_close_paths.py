"""Keep each final send and verified close on the same client timeline."""
from collections import Counter
import gzip
import json
import unittest

from . import public, test_split_history as history, vacancy_gate
from .. import dispatch
from ..gates import require


def classify(row):
    trace = row["trace"]
    parts = dispatch.path(trace)
    require(round(row["waiter_ms"] * dispatch.MS) == parts["elapsed"] >= dispatch.LIMIT,
            "expected missed deadline")
    start = trace["waiter"]["start"]

    def final(client):
        return tuple(client[key][-1] - start for key in ("sends", "sent", "verified"))

    first = min(final(c)[0] for c in trace["clients"])
    closes = [final(c) for c in trace["clients"] if c.get("announced")]
    require(closes and all(0 < a <= b <= c for a, b, c in closes), "closing reply")
    # Ties are possible. Only classify a mismatch if *none* of the
    # first attempting clients announced a close.
    if first >= dispatch.LIMIT:
        return "no timely attempt"
    if min(c[0] for c in closes) >= dispatch.LIMIT:
        return "no timely closing attempt"
    if min(c[1] for c in closes) >= dispatch.LIMIT:
        phase = "attempt only"
    elif min(c[2] for c in closes) >= dispatch.LIMIT:
        phase = "send returned"
    else:
        phase = "reply verified"
    return (phase, any(c[0] == first for c in closes), len(closes))


def audit():
    counts = Counter()
    pins = dict(history.PINS, mirror=vacancy_gate.MIRROR, drain=vacancy_gate.DRAIN, park=vacancy_gate.PARK)
    for arm, pin in pins.items():
        for reverse in ((False,) if arm == "paced" else (False, True)):
            path = history.HERE / (arm + "-split" + ("-reverse" if reverse else "") + ".jsonl.gz")
            with gzip.open(path, "rt") as stream:
                for line, (name, traced) in zip(stream, dispatch.order(reverse, public.pins(pin)), strict=True):
                    row = json.loads(line)
                    require((row["name"], row["sha256"], "trace" in row) == (name, pin, traced), "arm")
                    require(row["passed"] is (round(row["waiter_ms"] * dispatch.MS) < dispatch.LIMIT), "deadline")
                    if row["passed"]:
                        if traced:
                            require(dispatch.path(row["trace"])["elapsed"] == round(row["waiter_ms"] * dispatch.MS),
                                    "waiter duration")
                        counts["pass"] += 1
                    elif not traced:
                        counts["untraced"] += 1
                    else:
                        counts[classify(row)] += 1
    return counts


class ClosePaths(unittest.TestCase):
    def test_forward_two_watches(self):
        with gzip.open(history.HERE / "park-split.jsonl.gz", "rt") as stream:
            row, = (r for r in map(json.loads, stream)
                    if r["name"] == "2" and "trace" in r and not r["passed"])
        self.assertEqual(classify(row), ("send returned", False, 1))
        t = row["trace"]
        start = t["waiter"]["start"]
        first, closing = t["clients"][3], t["clients"][1]
        self.assertLess(first["sends"][-1], closing["sends"][-1])
        self.assertGreater(first["sent"][-1], start + dispatch.LIMIT)
        self.assertFalse(first.get("announced"))
        self.assertEqual(closing["announced"], [40])

        # Move only the closing client's send return. Moving that event
        # across the boundary must not change the waiter's own verdict.
        for offset, expected in ((0, "attempt only"), (-1, "send returned")):
            closing["sent"][-1] = start + dispatch.LIMIT + offset
            self.assertEqual(classify(row), (expected, False, 1))
            self.assertGreaterEqual(dispatch.path(t)["elapsed"], dispatch.LIMIT)
            self.assertFalse(row["passed"])

    def test_all_orders(self):
        self.assertEqual(audit(), Counter({
            "pass": 163, "untraced": 72, "no timely attempt": 56,
            ("attempt only", True, 2): 1,
            ("send returned", False, 1): 2, ("send returned", True, 1): 1,
            ("send returned", True, 2): 1,
            ("reply verified", False, 1): 1, ("reply verified", True, 1): 2,
            ("reply verified", True, 3): 1,
        }))
