"""Deliberate mistakes in proxy attribution. Never infer delivery from totals."""
from unittest import TestCase

from .run import account


class Accounting(TestCase):
    def setUp(self):
        self.rows = [
            "a 0 GET /echo PASSED 127.0.0.1:1 200 200",
            "c -2 GET /echo PASSED 127.0.0.1:2 200 200",
            "b -1 POST /sum PASSED 127.0.0.1:1 200 200",
            "d 1 GET /echo PASSED 127.0.0.1:2 200 200",
            "f -4 GET /echo PASSED 127.0.0.1:3 200 200",
            "c -3 POST /sum PASSED 127.0.0.1:2 200 200",
            "e 2 GET /echo PASSED 127.0.0.1:3 200 200",
        ]
        self.switches = [dict(reload=10, fresh=20, first_worker=0),
                         dict(reload=30, fresh=40, first_worker=1)]

    def check(self):
        turns = [[i, "checked", 1 + i * 20, 2 + i * 20] for i in range(3)]
        offers = dict(lanes=[dict(turns=turns)], period=0, attempted=3, failed=0)
        return account("\n".join(self.rows) + "\n", [1, 2, 3], list("abcdef"), offers, self.switches)

    def test_supervisor(self):
        self.assertEqual(self.check(), [2, 3, 2])

    def test_duplicate_in_place_of_another(self):
        self.rows[6] = self.rows[3]
        with self.assertRaises(ValueError):
            self.check()

    def test_duplicate_probe(self):
        self.rows[1] = self.rows[4]
        with self.assertRaises(ValueError):
            self.check()

    def test_first_worker_cannot_hold_the_post(self):
        self.switches[1]["first_worker"] = 0
        with self.assertRaisesRegex(ValueError, "wrong worker"):
            self.check()

    def test_origin_must_match_its_generation(self):
        self.rows[3] = self.rows[3].replace(":2 ", ":3 ")
        with self.assertRaisesRegex(ValueError, "wrong origin"):
            self.check()

    def test_no_early_or_late_routing(self):
        self.switches[0]["reload"] = 25
        with self.assertRaisesRegex(ValueError, "early switch"):
            self.check()
        self.switches[0]["reload"] = 10
        self.switches[1]["fresh"] = 19
        with self.assertRaisesRegex(ValueError, "late switch"):
            self.check()


class Captures(TestCase):
    def test_retained_switches_and_misses(self):
        import json
        from pathlib import Path
        from .run import MARKS, SECONDS, demand, run

        for name in ("results.json", "separate.json"):
            row = json.loads(Path(__file__).with_name(name).read_text())
            self.assertTrue(row["drained"] and row["checked_after"])
            self.assertEqual(row["final_free"], run.BUDGET)
            first, second = row["switches"]
            for step in (first, second):
                marks = [step[key] for key in MARKS]
                self.assertTrue(all(a < b for a, b in zip(marks, marks[1:])))
                self.assertGreater(step["steady_replies"], 0)
                self.assertEqual(step["free"], run.BUDGET)
            self.assertLess(first["stopped"], second["launch"])
            totals = row["outcomes"]
            self.assertEqual(sum(totals.values()), totals["Completed"])
            self.assertEqual(totals["Completed"], row["attempts"][1] + second["credit_queries"])
            checked = sum(w["checked"] for w in row["windows"])
            skipped = sum(w["skipped"] for w in row["windows"])
            self.assertEqual(checked + skipped, demand.TARGET * SECONDS)
            self.assertEqual(sum(row["attempts"]), checked + 4)
            self.assertGreater(skipped, 0)
            self.assertIn("unsent or failed offers", row["issues"])
            self.assertTrue(any(w["due_to_check_p99_ns"] > demand.TAIL_NS for w in row["windows"]))
            self.assertIn("mixed p99 over budget or absent", row["issues"])
            if "skipped_per_second" in row:
                self.assertEqual(sum(row["skipped_per_second"]), skipped)
