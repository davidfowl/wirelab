"""Challenge the link between a client's outcome and the recorded worker."""
import gzip
import json
from pathlib import Path
import unittest

from .replay import classify, replay


def trial(mode):
    with gzip.open(Path(__file__).with_name("trials.jsonl.gz"), "rt") as stream:
        return next(r for r in map(json.loads, stream)
                    if r["mode"] == mode and r["seed"] == 1 and r["clients"] == 9)


class ReplayTests(unittest.TestCase):
    def test_decision_boundaries(self):
        item = dict(due=10, write=12, queued=14, drained=15)
        self.assertEqual(classify(item, None), "no recorded eviction")
        self.assertEqual(classify(item, 9), "before due")
        self.assertEqual(classify(item, 10), "during dispatch lag")
        self.assertEqual(classify(item, 11), "during dispatch lag")
        self.assertEqual(classify(item, 12), "delivery order unknown")
        self.assertEqual(classify(item, 16), "delivery order unknown")
        # A punctual client has no dispatch lag to attribute.
        self.assertEqual(classify(dict(item, write=10), 10), "delivery order unknown")

    def test_missing_receipt_or_accept(self):
        for kind in ("request", "accept"):
            row = trial("late")
            row["events"].remove(next(e for e in row["events"] if e[0] == kind))
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                replay(row)

    def test_repeated_peer(self):
        row = trial("late")
        row["attempts"][1][0]["peer"] = row["attempts"][0][0]["peer"]
        with self.assertRaisesRegex(ValueError, "repeated peer"):
            replay(row)

    def test_duplicate_eviction(self):
        row = trial("late")
        index = next(i for i, event in enumerate(row["events"]) if event[0] == "evict")
        row["events"].insert(index, row["events"][index].copy())
        with self.assertRaises(ValueError):
            replay(row)

    def test_clock_order(self):
        row = trial("late")
        attempt = row["attempts"][0][0]
        attempt["queued"] = attempt["write"] - 1
        with self.assertRaisesRegex(ValueError, "client clock order"):
            replay(row)

        row = trial("late")
        attempt = row["attempts"][0][0]
        event = next(e for e in row["events"] if e[:2] == ["request", attempt["peer"]])
        event[2] = attempt["write"] - 1
        with self.assertRaisesRegex(ValueError, "worker before write"):
            replay(row)

    def test_balanced_summary_in_wrong_clients(self):
        row = trial("mixed")
        # Keep the total, number served and every outcome counter unchanged.
        counts = row["summary"]["completed"]
        counts[0] += 1
        counts[1] -= 1
        with self.assertRaisesRegex(ValueError, "per-client counts disagree"):
            replay(row)

    def test_pending_with_and_without_late_dispatch(self):
        row = trial("cutoff")
        waiter = row["attempts"][-1][0]
        event = next(e for e in row["events"] if e[:2] == ["request", waiter["peer"]])
        self.assertGreater(event[2], waiter["end"])
        observed = replay(row)
        self.assertEqual(observed["after_cutoff"], 1)
        self.assertEqual(observed["pending"], {"reply": 1})
        self.assertEqual((observed["zero"], observed["ok"]), (1, 8))
        row["events"].remove(event)
        self.assertEqual(replay(row), dict(observed, after_cutoff=0))

    def test_complete_matrix(self):
        from .replay import read
        with gzip.open(Path(__file__).with_name("trials.jsonl.gz"), "rt") as stream:
            lines = stream.readlines()
        mixed = [result for (_, mode, _), result in read(lines, 2) if mode == "mixed"]
        self.assertEqual(sum(r["ok"] for r in mixed), 2365)
        self.assertEqual(sum(r["attempts"] for r in mixed), 2371)
        self.assertEqual(sum(r["zero"] for r in mixed), 0)
        self.assertEqual(sum(r["after_cutoff"] for r in mixed), 1)
        self.assertCountEqual([m for r in mixed for m in r["misses"]],
                              ["before due"] * 4 + ["during dispatch lag"])
        for bad in (lines[:-1], lines + lines[:1], []):
            with self.assertRaises(ValueError):
                list(read(bad, 2))

    def test_control_requires_waiter(self):
        from .replay import control
        row = trial("prompt")
        row["events"] = [e for e in row["events"] if e[0] != "held"]
        with self.assertRaisesRegex(ValueError, "full listener"):
            control(row, replay(row))

    def test_direct_trials_are_separate(self):
        from .replay import DIRECT, read
        with gzip.open(Path(__file__).with_name("direct.jsonl.gz"), "rt") as stream:
            lines = stream.readlines()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            list(read(lines, 1))
        results = [result for _, result in read(lines, 1, DIRECT)]
        self.assertEqual(sum(r["reuse"] for r in results), 1195)
        self.assertFalse(any(r["misses"] for r in results))
        self.assertEqual([r["pending"] for r in results], [{}, {"reply": 1}])
