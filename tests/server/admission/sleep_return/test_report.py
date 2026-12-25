import json
import unittest

from .report import HERE, kind, metadata, validate, waits


class Timing(unittest.TestCase):
    def test_boundaries(self):
        for entry, marker, after, label in (
                (0, 99_999_999, 99_999_999, "short"),
                (0, 99_999_999, 100_000_000, "after"),
                (1, 100_000_000, 100_000_000, "entry"),
                (1, 100_000_001, 150_000_000, "native")):
            self.assertEqual(kind([0, entry, entry + 30_000_000, marker, after]), label)

    def test_changed_clock(self):
        correct = [10, 11, 30_000_011, 30_000_012, 30_000_013]
        for i, change in enumerate([12, 9, 30_000_012, 30_000_010, 30_000_011]):
            altered = correct.copy()
            altered[i] = change
            with self.assertRaises(ValueError):
                kind(altered)

    def test_no_attempt_after_last_sleep(self):
        peer = dict(sleep=[[1, 30_000_002], [31_000_000, 61_000_000]],
                    markers=[[1, 30_000_001, 30_000_002], [31_000_000, 61_000_000, 61_000_000]],
                    sends=[0, 1, 30_000_003])
        trace = dict(clients=[peer])
        self.assertEqual(len(list(waits(trace, "native"))), 1)
        with self.assertRaisesRegex(ValueError, "unexpected"):
            list(waits(trace, "python"))
        peer["markers"].pop()
        with self.assertRaisesRegex(ValueError, "missing"):
            list(waits(trace, "native"))

    def test_wrong_exchange(self):
        for change in ("timestamp", "deadline", "count", "label"):
            rows = (HERE / "first.jsonl").read_text().splitlines()
            row = next(r for r in map(json.loads, rows) if r["name"] == "2-ordinary-native")
            validate(row, row["name"])
            if change == "timestamp":
                row["misses"][0]["native"][0] -= 1
            elif change == "deadline":
                row["misses"][0]["native"][2] += 1
            elif change == "count":
                row["long"] -= 1
            else:
                row["kinds"]["native"] += row["kinds"].pop("after")
            with self.assertRaises(ValueError):
                validate(row, row["name"])

    def test_hidden_long_python_sleep(self):
        rows = (HERE / "first.jsonl").read_text().splitlines()
        row = next(r for r in map(json.loads, rows) if r["name"] == "3-ordinary-python")
        validate(row, row["name"])
        row["long"] = 0
        with self.assertRaisesRegex(ValueError, "missed sleep"):
            validate(row, row["name"])

    def test_missing_helper(self):
        settings = json.loads((HERE / "first.json").read_text())
        metadata(settings)
        del settings["builds"]["sleep_return.so"]
        with self.assertRaisesRegex(ValueError, "build identity"):
            metadata(settings)

    def test_impossible_sleep_percentiles(self):
        for value in (98.451, float("nan"), float("inf")):
            row = next(r for r in map(json.loads, (HERE / "first.jsonl").read_text().splitlines())
                       if r["name"] == "1-ordinary-python")
            row["sleep_ms"]["99"] = value
            with self.assertRaises(ValueError):
                validate(row, row["name"])

    def test_native_count_requires_overshoot(self):
        row = next(r for r in map(json.loads, (HERE / "first.jsonl").read_text().splitlines())
                   if r["name"] == "3-ordinary-native")
        row["kinds"].update(after=1, native=117)
        with self.assertRaises(ValueError):
            validate(row, row["name"])

    def test_retained_eof(self):
        from .summary import report
        rows = list(map(json.loads, (HERE / "first.jsonl").read_text().splitlines()))
        next(r for r in rows if r["misses"])["misses"][0]["error"] = "timeout"
        with self.assertRaisesRegex(ValueError, "EOF"):
            report(rows)

    def test_short_sleep_before_delayed_send_sample(self):
        client = json.loads((HERE / "client18.json").read_text())
        rows = map(json.loads, (HERE / "integration.jsonl").read_text().splitlines())
        launch = next(r for r in rows if r["name"] == "3-ordinary-native")
        miss = next(m for m in launch["misses"] if m["index"] == 18)
        for key, value in client["failure"].items():
            self.assertEqual(miss[key], value)
        self.assertEqual(miss["sleep"], client["sleep"][-1])
        self.assertEqual(miss["native"][1:4], client["markers"][-1])
        self.assertEqual(kind(miss["native"]), "short")
        previous, attempt = client["sends"][-2:]
        self.assertEqual(attempt - previous, miss["since_send_ns"])
        self.assertEqual(attempt - client["replies"][-1], miss["pause_ns"])
        self.assertEqual(client["sent"][-1] - attempt, 324_241_339)
        self.assertEqual(miss["failed"] - client["sent"][-1], 116_142)
