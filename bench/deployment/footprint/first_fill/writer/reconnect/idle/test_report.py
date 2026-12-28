import unittest

from . import report


class Paired(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = report.turnover.base.read(report.HERE / "trials.jsonl")

    def rejected(self):
        with self.assertRaises(ValueError):
            report.check(self.pins, self.rows)

    def test_complete(self):
        report.check(self.pins, self.rows)
        self.assertEqual(44, len(self.rows))

    def test_repeat_must_use_stock(self):
        self.rows[2]["binary"] = self.pins["idle/Store"]
        self.rejected()

    def test_copy_of_stock_in_place_of_repeat(self):
        self.rows[2]["cycles"] = self.rows[0]["cycles"]
        self.rejected()

    def test_missing_batch(self):
        del self.rows[30:36]
        self.rejected()

    def test_relabelled_candidate(self):
        self.rows[1]["server"] = "stock"
        self.rejected()

    def test_nonidentical_probe_settings(self):
        self.rows[-1]["config"]["GCConserveMem"] = "9"
        self.rejected()

    def test_no_final_get(self):
        self.rows[4]["cycles"][3]["final_checked"] = 0
        self.rejected()
