import json
import unittest

from .report import HERE, LIMIT, classify, validate


def sample():
    return [0, 1, 30_000_001, 30_000_002, LIMIT - 1, LIMIT, 1, LIMIT + 1]


class Restore(unittest.TestCase):
    def test_edges(self):
        record = sample()
        self.assertEqual(classify(record, "restore"), "during")
        record[4:7] = [LIMIT, LIMIT, 0]
        self.assertEqual(classify(record, "restore"), "before-restore")
        record[4:7] = [LIMIT - 2, LIMIT - 1, 1]
        self.assertEqual(classify(record, "restore"), "after-restore")
        record[-1] = LIMIT - 1
        self.assertEqual(classify(record, "restore"), "short")

    def test_wrong_samples(self):
        for index, value in ((1, True), (2, 30_000_002), (3, 1), (4, 0),
                             (5, LIMIT + 2), (6, 2), (6, -1)):
            record = sample()
            record[index] = value
            with self.subTest(index=index), self.assertRaises(ValueError):
                classify(record, "restore")
        with self.assertRaises(ValueError):
            classify(sample(), "wake")

    def test_saved_windows(self):
        rows = list(map(json.loads, (HERE / "first.jsonl").read_text().splitlines()))
        row = next(r for r in rows if r["name"].endswith("restore") and r["retained"])
        validate(row, "restore")
        last = row["retained"].pop()
        with self.assertRaises(ValueError):
            validate(row, "restore")
        row["retained"].append(last)
        last[-1] = last[2][-1] - 1
        with self.assertRaises(ValueError):
            validate(row, "restore")

    def test_failed_request(self):
        row = dict(before=[0, 0, 0], after=[LIMIT + 2], included=4954, restore_cpu_ns=1, client_cpu_ns=2, replies=5209, failed=1,
                   pause_ms={"100": 100}, sleep_overshoot_ms={"100": 70},
                   pauses_at_least_100ms=1, retained=[[0, 2, sample(), 0, LIMIT + 1]],
                   misses=[dict(index=0, number=2, sleep=[0, LIMIT + 1],
                                previous=dict(verified=0, next=LIMIT + 1))])
        self.assertEqual(validate(row, "restore")["during"], 1)
        for bad in (0, 3):
            with self.assertRaises(ValueError):
                validate(dict(row, restore_cpu_ns=bad), "restore")
        row["misses"][0]["previous"]["next"] += 1
        with self.assertRaises(ValueError):
            validate(row, "restore")

    def test_omitted_sleeps_need_time(self):
        rows = {r["name"]: r for r in map(json.loads, (HERE / "first.jsonl").read_text().splitlines())}
        row = rows["1-pipelined-restore"]
        first = row["retained"][0]
        first[1] = 40
        with self.assertRaisesRegex(ValueError, "feasible window"):
            validate(row, "restore")
        first[1] = 12  # Enough slack to hide one omitted sleep.
        validate(row, "restore")

        row = rows["2-pipelined-restore"]
        a, b = row["retained"][:2]
        a[1], b[1] = b[1], a[1]
        with self.assertRaisesRegex(ValueError, "out of order"):
            validate(row, "restore")

    def test_recorded_maxima(self):
        rows = map(json.loads, (HERE / "first.jsonl").read_text().splitlines())
        row = next(r for r in rows if r["name"] == "1-pipelined-restore")
        record = row["retained"][0]
        sleep = record[2]
        sleep[5] = sleep[-1] = record[-1] = sleep[0] + 300_000_000
        with self.assertRaisesRegex(ValueError, "pause exceeds"):
            validate(row, "restore")
        row["pause_ms"]["100"] = 300.001
        with self.assertRaisesRegex(ValueError, "overshoot exceeds"):
            validate(row, "restore")

    def test_integration_losses(self):
        rows = list(map(json.loads, (HERE / "integration.jsonl").read_text().splitlines()))
        self.assertEqual(sum(r["failed"] for r in rows), 7)
        self.assertEqual(sum(r["unattempted"] for r in rows), 194)
        for row in rows:
            samples = {(i, j): s for i, j, s, _, _ in row["retained"]}
            for miss in row["misses"]:
                self.assertTrue(row["name"].endswith("observed-wake"))
                sample = samples[miss["index"], miss["number"]]
                worker = miss["worker"]
                self.assertLess(sample[3], sample[0] + LIMIT)
                self.assertLess(sample[0] + LIMIT, worker["candidate"])
                self.assertLessEqual(worker["candidate"], worker["decision_ns"])
                self.assertLess(worker["decision_ns"], sample[-1])
                self.assertLessEqual(sample[-1], worker["follow"])
