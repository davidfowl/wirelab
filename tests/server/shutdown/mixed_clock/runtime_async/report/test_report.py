"""Check the additional evidence at each milestone and retain both failed schedules."""
import subprocess
import unittest

from .replay import HERE, check_lean, episode, publication, records, repeats, traced


class Report(unittest.TestCase):
    def setUp(self):
        self.rows = records(HERE / "pair.jsonl")
        self.controls = records(HERE / "controls.jsonl")

    def test_results(self):
        self.assertEqual(episode(self.rows), [(10, "late stop"), (11, "partial 3")])
        pins = self.rows[-1]["hosts"]
        self.assertEqual(check_lean(self.rows[:-2] + repeats(HERE, pins)), 96)

    def test_opposite_checks(self):
        for row, passed in zip(self.controls, (0, 1), strict=True):
            self.assertEqual(row["reports"]["2"]["line"], "interrupted 3")
            self.assertEqual(row["decision"]["passed"], passed)
            row["decision"]["passed"] = 1 - passed
            with self.assertRaises(ValueError):
                traced(row)

    def test_missing_byte(self):
        row = self.controls[0]
        point = row["points"]["2"][-1]
        self.assertLess(row["writers"][1]["printed"], point["before"][0])
        point["pending"] -= 1
        with self.assertRaisesRegex(ValueError, "missing completed print"):
            traced(row)

    def test_lean_missing_own_bytes(self):
        row = self.controls[0]
        row["points"]["2"][-1]["pending"] = 13
        with self.assertRaises(subprocess.CalledProcessError) as error:
            check_lean([row])
        self.assertIn("missing writer 2 bytes", error.exception.output)

    def test_bytes_before_entry(self):
        row = self.controls[0]
        row["points"]["2"][0]["pending"] = 1
        with self.assertRaisesRegex(ValueError, "bytes before print"):
            traced(row)

    def test_partial_prefix_is_indistinguishable_inside_bracket(self):
        # The call spans this constructed sample. Either no bytes or a
        # partial line could already have reached the pipe.
        row = self.controls[0]
        w = row["writers"][2]
        for n in (0, 5, 14):
            publication(row, "2", dict(before=[w["printing"]], checked=w["printed"], pending=n))

    def test_milestone_placement(self):
        row = self.rows[1]
        row["points"]["2"][0]["received"] += 65536
        with self.assertRaisesRegex(ValueError, "milestone"):
            traced(row)

    def test_late_stamp(self):
        self.rows[9]["verdict"]["error"] = self.rows[9]["verdict"]["error"].replace("2097.0", "1997.0")
        with self.assertRaises(ValueError):
            episode(self.rows)

    def test_callback_must_follow_arm_allowance(self):
        row = self.rows[9]
        row["clock"]["callback"] = round(row["portable"]["2"]["origin"] * 1e9) + 950_000_000
        with self.assertRaisesRegex(ValueError, "unordered"):
            episode(self.rows)

    def test_draining_cannot_predate_pipe_read(self):
        self.rows[10]["observation"]["draining_ms"] = 0
        with self.assertRaisesRegex(ValueError, "common stop origin"):
            episode(self.rows)

    def test_lost_compiler_overlap(self):
        clock = self.rows[9]["portable"]["3"]
        clock["after"]["blood"] = clock["before"]["blood"]
        self.assertIn((10, "no blood tick for 3"), episode(self.rows))

    def test_ordinary_host_substitution(self):
        self.rows[1]["host"] = self.rows[0]["host"]
        with self.assertRaisesRegex(ValueError, "host changed"):
            episode(self.rows)

    def test_wrong_scheduler_counter(self):
        self.rows[10]["points"]["3"][0]["before"][2] = -1
        with self.assertRaisesRegex(ValueError, "client counters"):
            episode(self.rows)
