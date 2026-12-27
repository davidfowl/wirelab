"""Keep negative results visible and verify trial identities and budgets."""
import unittest

from .report import SERIES, archive, check, outside


class WriteWait(unittest.TestCase):
    def setUp(self):
        self.rows = {case: archive(case) for case in SERIES}

    def test_replay(self):
        check(self.rows)

    def test_swapped_control(self):
        rows = self.rows["6 MiB"]
        rows[2]["binary"] = rows[1]["binary"]
        with self.assertRaisesRegex(ValueError, "binary identity"):
            check(self.rows)

    def test_same_executable_as_caller(self):
        for rows in self.rows.values():
            ordinary = rows[0]["binary"]
            for row in rows:
                if row["arm"] == "park":
                    row["binary"] = ordinary
        with self.assertRaisesRegex(ValueError, "distinct builds"):
            check(self.rows)

    def test_copied_round(self):
        rows = self.rows["immediate"]
        duplicate = next(r for r in rows if r["round"] == 2 and r["arm"] == "ordinary")
        duplicate.update(rows[0], round=2)
        with self.assertRaisesRegex(ValueError, "trial order"):
            check(self.rows)

    def test_deadline_is_strict(self):
        row = self.rows["paused"][0]
        row["end"] = row["start"] + 10**9
        with self.assertRaisesRegex(ValueError, "one second"):
            check(self.rows)

    def test_no_mixing_schedules(self):
        self.rows["paused"][0]["immediate"] = True
        with self.assertRaisesRegex(ValueError, "probe timing"):
            check(self.rows)

    def test_pipelined_replies_required(self):
        self.rows["immediate"][0]["drained"] = False
        with self.assertRaisesRegex(ValueError, "plain drain"):
            check(self.rows)

    def test_prompt_request_count(self):
        self.rows["3 B"][0]["requests"] -= 1
        with self.assertRaisesRegex(ValueError, "prompt workload"):
            check(self.rows)

    def test_wrong_body_size(self):
        self.rows["1 MiB"][0]["mib_per_s"] /= 2
        with self.assertRaisesRegex(ValueError, "throughput"):
            check(self.rows)

    def test_observe_after_client_exit(self):
        wave = self.rows["quiet"][0]["wave2"]
        wave["sampled"] = wave["ended"] + 999_999_999
        with self.assertRaisesRegex(ValueError, "short quiet interval"):
            check(self.rows)

    def test_both_controls(self):
        # A tie, or winning against only one copy, stays inside the spread.
        groups = {"ordinary": [2, 5, 7, 1], "repeat": [3, 2, 4, 2], "park": [1, 3, 8, 2]}
        values = {arm: [dict(cost=n) for n in rows] for arm, rows in groups.items()}
        self.assertEqual(outside(values, "park", "cost"), (1, 1))
