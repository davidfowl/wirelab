"""Reject stale identities and overconfident claims about a lost return."""
from copy import deepcopy
import gzip
import json
import unittest

from . import replay


class Trace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with gzip.open(replay.HERE / "diagnostic.jsonl.gz", "rt") as stream:
            cls.rows = list(map(json.loads, stream))

    def test_replay(self):
        self.assertEqual(replay.review(self.rows), [
            "announced on return", "late attempt after retirement", "retired before target", [], [],
        ])
        for row in self.rows[3:]:
            self.assertTrue(row["passed"])
            self.assertTrue(all(event[0] == "A" for event in row["events"]))

    def test_independent_repeat(self):
        with gzip.open(replay.HERE / "repeat.jsonl.gz", "rt") as stream:
            rows = list(map(json.loads, stream))
        self.assertEqual(rows[0]["sha256"], self.rows[0]["sha256"])
        self.assertEqual(replay.review(rows), [
            "announced on return", "late attempt after retirement", "retired before target", [], [],
        ])
        self.assertEqual([sum(row["done"]) for row in rows[3:]], [670, 2048])
        self.assertTrue(all(row["passed"] for row in rows[3:]))

    def test_no_unanswered_extra_send(self):
        for original in self.rows[3:]:
            row = deepcopy(original)
            terminal = "reply" if row["case"] == "cost" else "wake"
            events = next(stream for _, stream in row["clients"] if stream[-1][0] == terminal)
            stamp = events[-1][1]
            if terminal == "reply":
                events.extend([["sleep", stamp + 1, 30_000_000], ["wake", stamp + 30_000_001]])
                stamp = events[-1][1]
            events.extend([["send", stamp + 1], ["queued", stamp + 2]])
            admitted, retired = replay.watcher(row["events"], [])
            with self.subTest(case=row["case"]), self.assertRaisesRegex(ValueError, "unfinished connection"):
                replay.repeated(row, admitted, retired)

    def test_no_forgiven_wave(self):
        row = deepcopy(self.rows[1])
        row["passed"] = True
        admitted, retired = replay.watcher(row["events"], [])
        with self.assertRaisesRegex(ValueError, "wrong verdict"):
            replay.single(row, admitted, retired)

    def test_no_missing_client_wake(self):
        row = deepcopy(self.rows[-1])
        for _, events in row["clients"]:
            if any(event[0] == "wake" for event in events):
                events.remove(next(event for event in events if event[0] == "wake"))
                break
        admitted, retired = replay.watcher(row["events"], [])
        with self.assertRaisesRegex(ValueError, "missing client event"):
            replay.repeated(row, admitted, retired)

    def test_no_early_poll(self):
        rows = deepcopy(self.rows)
        [attempt] = [e for e in rows[1]["events"] if e[0] == "R"]
        # Leave the generation and ordered clocks intact. Start the apparent
        # idle wait one nanosecond before the eligibility sample.
        attempt[3] = attempt[6] - 1
        with self.assertRaisesRegex(ValueError, "ineligible peer"):
            replay.review(rows)

    def test_missing_or_stale(self):
        row = self.rows[1]
        [victim] = [line for line in row["events"] if line[0] == "R"]
        events = [line for line in row["events"] if line[:3] != ["A", *victim[1:3]]]
        with self.assertRaisesRegex(ValueError, "no admission|stale slot"):
            replay.watcher(events, [])
        events = deepcopy(row["events"])
        events[events.index(victim)][2] += 1
        with self.assertRaisesRegex(ValueError, "stale slot"):
            replay.watcher(events, [])

    def test_overlapping_boundaries(self):
        self.assertEqual(replay.crossing(None, 5, 10, 11), "no retirement recorded")
        self.assertEqual(replay.crossing((10, 12), 13, 16, 17), "retired before target")
        self.assertEqual(replay.crossing((10, 12), 9, 13, 17), "late attempt after retirement")
        self.assertEqual(replay.crossing((10, 12), 5, 6, 9), "client write returned before final poll")
        for times in ((12, 13, 14), (9, 12, 14), (5, 6, 10), (5, 9, 13), (10, 13, 14)):
            self.assertEqual(replay.crossing((10, 12), *times), "overlap unresolved")
