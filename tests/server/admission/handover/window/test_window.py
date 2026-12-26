"""Preserve the controlled differences even when all candidates build."""
from collections import Counter
import unittest

from .cost import validate
from .replay import HERE, audit, read, review


class TestWindow(unittest.TestCase):
    def test_archive(self):
        rows = review()
        self.assertEqual(Counter(r["policy"] for r in rows), dict(window=66, current=66, long=16))
        self.assertEqual(Counter((r["policy"], r["case"]) for r in rows if not r["passed"]),
                         {("current", "reuse"): 8, ("current", "crowded"): 1, ("long", "waiter"): 8})
        [miss] = [r for r in rows if r["case"] == "crowded" and not r["passed"]]
        self.assertEqual((miss["noticed"], miss["lost"], miss["lost_new"]), (1, 0, 0))

        # Window.budget is conditional. Match all four candidate probe
        # observations to its premises, including latency after selection.
        costs = []
        for row in rows:
            if (row["policy"], row["case"], row["kind"]) != ("window", "waiter", "probe"):
                continue
            worker = row["retired"]
            mine, start = worker["idle"][0], row["start_ns"]
            first, ma = worker["notice"]
            second, mb = worker["select"]
            self.assertLessEqual(mine, start)
            self.assertLessEqual(mine + 700_000_000, first)
            self.assertLessEqual(ma + 100_000_000, first)
            self.assertLessEqual(mb + 100_000_000, second)
            a = max(0, first - max(start, mine + 700_000_000) - 100_000_000)
            b = max(0, second - first - 50_000_000)
            costs.append(a + b + row["received_ns"] - second)
        self.assertEqual(len(costs), 4)
        self.assertLess(max(costs), 150_000_000)

    def test_contradictions(self):
        _, *rows = read(HERE / "reuse.jsonl")
        row = next(r for r in rows if r["kind"] == "probe" and not r["passed"])
        with self.assertRaisesRegex(ValueError, "unordered"):
            audit(dict(row, reuse_send_ns=row["target_ns"] - 1))
        del row["oldest"]["select"]
        with self.assertRaisesRegex(ValueError, "missing reuse decision"):
            audit(row)
        _, *rows = read(HERE / "series.jsonl")
        busy = next(r for r in rows if r["case"] == "busy")
        with self.assertRaisesRegex(ValueError, "busy counts"):
            audit(dict(busy, failed=1, losses=[{}], unattempted=-1))
        crowded = next(r for r in rows if r["case"] == "crowded")
        with self.assertRaisesRegex(ValueError, "reply count"):
            audit(dict(crowded, batches=1))

    def test_matched_work(self):
        records = read(HERE / "fixed.jsonl")
        rows = validate(records, True)
        self.assertEqual(len(rows), 36)
        self.assertEqual(sum(row["batches"] for row in rows), 36 * 640)
        first = rows[0]
        for changed, reason in [
            (dict(batches=639), "unequal work"),
            (dict(least=39), "unequal work"),
            (dict(elapsed_ns=10_000_000_000), "late completion"),
            (dict(reconnects=first["reconnects"] + 1), "reconnect count"),
            (dict(load="competing"), "trial order"),
        ]:
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, reason):
                validate([records[0], dict(first, **changed), *rows[1:]], True)
