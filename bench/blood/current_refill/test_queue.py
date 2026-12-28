"""Counterexamples for both performance comparisons and the reuse gate."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from . import queue_full, queue_trial, share

HERE = Path(__file__).parent


class Stores(unittest.TestCase):
    def setUp(self):
        self.rows = (HERE / "queue.jsonl").read_text().splitlines()

    def test_same_cases_in_reverse(self):
        other = (HERE / "queue-reverse.jsonl").read_text().splitlines()
        for lines, reverse in ((self.rows, False), (other, True)):
            groups, samples = queue_trial.read(lines, reverse)
            self.assertEqual(len(samples), 48)
            self.assertTrue(all(len(group) == 6 for group in groups.values()))
            with redirect_stdout(StringIO()):
                self.assertEqual(queue_trial.decision(groups), 1)

    def test_missing_launch(self):
        with self.assertRaises(ValueError):
            queue_trial.read(self.rows[:-1])

    def test_wrong_server(self):
        with self.assertRaisesRegex(ValueError, "build"):
            row = json.loads(self.rows[0])
            row["sha256"] = share.PINS["shipping"]
            queue_trial.read([json.dumps(row), *self.rows[1:]])

    def test_empty_watch_and_excess_occupancy(self):
        row = json.loads(self.rows[5])
        self.assertEqual(row["arm"], "four")
        row["occupancy"] = [100]
        queue_trial.read([*self.rows[:5], json.dumps(row), *self.rows[6:]])
        for counts in ([101], [0, 100], [20]*5):
            row["occupancy"] = counts
            with self.assertRaisesRegex(ValueError, "partition"):
                queue_trial.read([*self.rows[:5], json.dumps(row), *self.rows[6:]])

    def test_local_bound_even_if_total_fits(self):
        row = json.loads(self.rows[11])
        row["occupancy"] = [231, 256, 256, 257]
        with self.assertRaisesRegex(ValueError, "partition"):
            queue_trial.read([*self.rows[:11], json.dumps(row), *self.rows[12:]])

    def test_sharing_does_not_buy_throughput(self):
        lines = (HERE / "share.jsonl").read_text().splitlines()
        groups = share.read(lines)
        with redirect_stdout(StringIO()):
            self.assertEqual(share.decision(groups), 1)
        row = json.loads(lines[0])
        row["row"]["checked"] -= 1
        with self.assertRaisesRegex(ValueError, "missing replies"):
            share.read([json.dumps(row), *lines[1:]])

    def test_faster_but_more_cpu(self):
        groups = {(size, arm): [(10, 10, 1, 1, 10)] for size in (100, 1000) for arm in queue_trial.ORDER}
        for count in (100, 1000):
            for arm in ("two", "four"):
                groups[count, arm] = [(11, 9, 1, 1, 9)]
        with redirect_stdout(StringIO()):
            self.assertEqual(queue_trial.decision(groups), 0)
            groups[1000, "two"] = [(11, 11, 1, 1, 9)]
            self.assertEqual(queue_trial.decision(groups), 1)

    def test_same_count_wrong_owner(self):
        rows = list(map(json.loads, (HERE / "queue-full.jsonl").read_text().splitlines()))
        point = next(r for r in rows if r["count"] == 2 and r["waiting"] == 1 and r["name"] == "bounded")
        self.assertEqual((len(point["closed"]), point["reused"]), (1, 512))
        with self.assertRaisesRegex(ValueError, "wrong set"):
            queue_full.sockets(point, 512, 1)
        queue_full.sockets(dict(point, closed=[0]), 512, 1)
