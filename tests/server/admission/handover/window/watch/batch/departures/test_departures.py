from copy import deepcopy
import subprocess
import unittest

from . import replay


class Departures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.words, cls.small = replay.review(replay.HERE)
        cls.traces = {r["case"]: r for r in cls.rows if r["policy"] == "instrumented"}

    def test_ordinary_builds(self):
        self.assertEqual(len(self.rows), 30)
        for block, total in enumerate((320, 29, 25, 320)):
            rows = [r for r in self.rows if r["block"] == block]
            self.assertEqual(sum(len(r["closed"]) for r in rows), total)
            self.assertEqual(sum(len(r["arrivals"]) for r in rows), 41)
            self.assertEqual(sum(len(r["departures"]) for r in rows), 24)
            one = next(r for r in rows if r["case"] == "one")
            self.assertEqual(len(one["closed"]), 1 if one["policy"] == "wide" else 64)

    def test_reuse_and_second_waiter(self):
        for name, returned, timely in (("current", 0, 12), ("long", 10, 10), ("wide", 10, 12)):
            rows = [r for r in self.small if r["policy"] == name]
            waves = [w for r in rows for w in r.get("waves", [])]
            self.assertEqual(sum("reuse_reply_ns" in w for w in waves), returned)
            self.assertEqual(sum(w["waiter_ok"] for w in waves), timely)
            if name == "wide":
                self.assertEqual(len(rows), 26)
                self.assertTrue(all(replay.passed(r["case"], r) for r in rows))

    def test_departure_does_not_count_until_release(self):
        self.assertEqual(replay.lean(["SRDA", "SDA"]), [(1, 0), (0, 0)])
        # Same counts, but the server retired with a place already free.
        for word in ("SDRA", "RSDA", "SSAARR"):
            with self.subTest(word=word), self.assertRaises(subprocess.CalledProcessError) as exc:
                replay.lean([word])
            self.assertIn("invalid admission order", exc.exception.stderr)

    def test_unobserved_departure(self):
        row = deepcopy(self.traces["empty"])
        row["events"].pop()
        with self.assertRaisesRegex(ValueError, "missing departure"):
            replay.history(row)

    def test_retirement_in_wrong_place(self):
        row = deepcopy(self.traces["one"])
        row["owners"][0], row["owners"][1] = row["owners"][1], row["owners"][0]
        with self.assertRaisesRegex(ValueError, "wrong retirement"):
            replay.history(row)

    def test_admission_before_vacancy(self):
        row = deepcopy(self.traces["one"])
        row["events"][1][1] = row["owners"][1]
        with self.assertRaisesRegex(ValueError, "occupied slot"):
            replay.history(row)

    def test_no_extra_second(self):
        row = deepcopy(self.traces["one"])
        row["arrivals"][0][-1] = row["arrivals"][0][0] + replay.WINDOW
        row["elapsed_ns"] = row["arrivals"][0][-1]
        with self.assertRaisesRegex(ValueError, "deadline"):
            replay.audit(row)

    def test_last_admission_missing(self):
        row = deepcopy(self.traces["one"])
        self.assertEqual(row["events"].pop()[0], "A")
        with self.assertRaisesRegex(ValueError, "missing or extra admission"):
            replay.history(row)

    def test_registration_after_verified_reply(self):
        row = deepcopy(self.traces["one"])
        row["events"][-1][2] = row["arrivals"][0][-1] + 1
        with self.assertRaisesRegex(ValueError, "reply before registration"):
            replay.history(row)

    def test_departure_without_observation(self):
        row = deepcopy(self.traces["empty"])
        row["events"][-1][-1] = row["elapsed_ns"] + 1
        with self.assertRaisesRegex(ValueError, "unordered slot event"):
            replay.history(row)

    def test_survivor_must_reply(self):
        row = deepcopy(self.traces["before"])
        row["served"] -= 1
        with self.assertRaisesRegex(ValueError, "missing survivor"):
            replay.audit(row)
