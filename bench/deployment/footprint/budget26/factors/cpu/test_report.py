"""Clock boundary controls independent of the observed miss distribution."""
from copy import deepcopy
import subprocess
from unittest import TestCase

from . import report


class Windows(TestCase):
    def test_whole_scan_required(self):
        scans = [[0, 2], [3, 5], [6, 8], [10, 13], [14, 15], [16, 18]]
        self.assertEqual(report.bracket(scans, 2, 4, 0, 11), (scans[0], scans[2], scans[3], scans[5]))
        self.assertEqual(report.bracket(scans[:-1], 2, 4, 0, 11), "open")
        self.assertEqual(report.bracket(scans, 2, 4, 0, 5), "gap")
        a, b, c, d = report.bracket(scans, 2, 4, 0, 6)
        self.assertIs(b, c)
        self.assertEqual((a, d), (scans[0], scans[3]))

    def test_missing_control_widens_median(self):
        prompt = [[(1, 2)], [(3, 4)]]
        self.assertEqual(list(report.compare([(4, 8)], prompt)), ["above"])
        prompt.append(report.conservative("open")[:1])
        self.assertEqual(list(report.compare([(4, 8)], prompt)), ["overlap"])
        self.assertEqual(list(report.compare([(0, 0)], prompt)), ["below"])

    def test_lean(self):
        cmd = ["lean", "-DwarningAsError=true", "--run", report.HERE / "Window.lean"]
        inputs = "3 5 7 17 10 12 20 22 100 110 125 140\n"
        self.assertEqual(subprocess.check_output(cmd, text=True, input=inputs), "15 40\n")
        for bad, message in ((inputs.replace("12 20", "11 20"), "invalid clock brackets"),
                             (inputs.replace("125", "109"), "decreasing CPU counter")):
            result = subprocess.run(cmd, text=True, input=bad, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(message, result.stderr)


class Archive(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, _ = report.load(report.HERE / "trials.jsonl")

    def setUp(self):
        self.row = deepcopy(self.rows[0])

    def test_sample_reversal(self):
        self.row["scans"][2][5] = self.row["scans"][-1][5] + 1
        with self.assertRaisesRegex(ValueError, "clock reversal"):
            report.checked(self.row)

    def test_inconsistent_origin(self):
        self.row["done"] = self.row["go"] + self.row["wall_ns"] - 1
        with self.assertRaisesRegex(ValueError, "origin bracket"):
            report.checked(self.row)

    def test_unmatched_thread(self):
        self.row["threads"][0][2] = self.row["threads"][0][0] + 1
        with self.assertRaisesRegex(ValueError, "matched threads"):
            report.checked(self.row)

    def test_wrong_clock(self):
        self.row["cpu_ns"] += 1
        with self.assertRaisesRegex(ValueError, "process clocks"):
            report.checked(self.row)
