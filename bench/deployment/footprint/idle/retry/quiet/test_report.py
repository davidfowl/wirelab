from contextlib import redirect_stdout
from io import StringIO
import unittest

from . import report


class Quiet(unittest.TestCase):
    def setUp(self):
        self.rows = report.prior.read(report.HERE)
        self.samples = self.rows[1]["phases"][1]["samples"]

    def test_original_misses_stay_visible(self):
        output = StringIO()
        with redirect_stdout(output):
            report.report(self.rows)
        self.assertIn("stock idle zero-retention target FAIL", output.getvalue())

    def test_one_retained_array_fails(self):
        for row in self.rows:
            if row["arm"] == "retry":
                for phase in row["phases"]:
                    for item in phase["samples"]:
                        item.update(positive=0, retained=0)
        with redirect_stdout(StringIO()):
            self.assertEqual(report.report(self.rows), 0)
            for index, sample in enumerate(self.samples):
                sample.update(positive=1, retained=int(index > 0))
            self.assertEqual(report.report(self.rows), 1)

    def test_reject_stock_archive(self):
        with self.assertRaisesRegex(ValueError, "unexpected build"):
            report.check(report.prior.read(report.prior.HERE))

    def test_control_lost_destination(self):
        self.rows[-1]["phases"][0]["samples"][0]["positive"] -= 1
        with self.assertRaisesRegex(ValueError, "control lost"):
            report.check(self.rows)

    def test_short_followup(self):
        self.samples[2]["elapsed_ns"] = self.samples[1]["elapsed_ns"] + 1_999_999_999
        with self.assertRaisesRegex(ValueError, "short pause"):
            report.check(self.rows)

    def test_different_operation(self):
        self.samples[-1].update(advanced=1, same=999)
        with self.assertRaisesRegex(ValueError, "operation or array changed"):
            report.check(self.rows)
