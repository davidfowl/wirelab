from copy import deepcopy
import unittest

from . import report


class Handoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pins, cls.rows = report.frames.read(report.HERE)
        cls.trials = report.read(report.HERE / "timing.jsonl")

    def test_experiment(self):
        original, _ = report.frames.read(report.frames.HERE)
        self.assertEqual(original["stock/host/Http11.dll"], self.pins["stock/host/Http11.dll"])
        self.assertNotEqual(original["clear/host/Http11.dll"], self.pins["clear/host/Http11.dll"])
        for row in self.rows:
            refs = row["empty"]["previous"]
            if row["arm"] == "stock":
                self.assertEqual(refs["holding"], row["groups"] * row["peers"] + int(row["peers"] != 0))
            else:
                self.assertEqual(refs["holding"], 0)
                self.assertLessEqual(refs["disposed"], 1)
        observed = "\n".join(report.frames.trace(self.pins, self.rows)) + "\n"
        self.assertEqual((report.HERE / "observed.trace").read_text(), observed)

    def test_timing(self):
        report.costs.trials(self.trials)
        self.assertEqual(sum(t["load"]["checked"] for t in self.trials), 1512000)
        for change in (lambda rows: rows.pop(),
                       lambda rows: rows[0].update(build=rows[1]["build"]),
                       lambda rows: rows[0]["load"].update(checked=39999)):
            altered = deepcopy(self.trials)
            change(altered)
            with self.assertRaises(ValueError):
                report.costs.trials(altered)
