"""Check the observed wait mechanism, sample boundaries and process outcomes."""
import json
import unittest

from . import compare, parked, trace, wake


def recorded(name):
    return [json.loads(line) for line in (compare.HERE / name).read_text().splitlines()]


class Wait(unittest.TestCase):
    def test_trace(self):
        ordinary, idle = recorded("events.jsonl")
        for row in (ordinary, idle):
            self.assertEqual(row["sha256"], compare.PINS[row["arm"]])
        self.assertEqual(trace.check(ordinary["events"], False), [])
        spans = trace.check(idle["events"], True)
        self.assertEqual(spans, [[8388608], []])

    def test_timeout_with_charged_uploads(self):
        for first, row in zip(("fixed", "chunks"), recorded("parked.jsonl"), strict=True):
            parked.check(row, first, compare.PINS["idle"])
            row["held"][1] = 65536
            with self.assertRaisesRegex(ValueError, "credit across pause"):
                parked.check(row, first, compare.PINS["idle"])

    def test_repeating_timer(self):
        events = recorded("events.jsonl")[1]["events"]
        index = events.index(["wait", 500, 0])
        events.insert(index + 1, ["wait", 500, 0])
        with self.assertRaisesRegex(ValueError, "repeated timer"):
            trace.check(events, True)

    def test_advice_does_not_prove_unmapping(self):
        events = recorded("events.jsonl")[1]["events"]
        with self.assertRaisesRegex(ValueError, "no large span"):
            trace.check([e for e in events if e[0] != "munmap"], True)


class Samples(unittest.TestCase):
    def test_first_reply(self):
        rows = list(wake.verify(recorded("wake.jsonl"), compare.PINS))
        self.assertEqual(len(rows), 16)
        self.assertTrue(all(row["idle_ns"] >= 800_000_000 for row in rows))

    def test_broken_observations(self):
        for field in ("binary", "overlap", "sample", "clock", "checksum", "drain"):
            rows = recorded("wake.jsonl")
            row = rows[0]
            if field == "binary":
                row["sha256"] = rows[1]["sha256"]
            elif field == "overlap":
                row["samples"][0][1] = row["refund_ns"] + 250_000_001
            elif field == "sample":
                row["samples"][1][0] = row["refund_ns"] + 249_999_999
            elif field == "clock":
                row["server_ns"][2] = 0
            elif field == "checksum":
                row["response"] = ""
            else:
                row["drained"] = False
            with self.subTest(field=field), self.assertRaises(ValueError):
                list(wake.verify(rows, compare.PINS))

    def test_paired_series(self):
        rows = list(compare.verify(compare.HERE / "runs"))
        self.assertEqual(len(rows), 16)
        self.assertEqual(sum(row["served"] for row in rows), 5184)
        self.assertEqual(sum(row["errors"] for row in rows), 0)
