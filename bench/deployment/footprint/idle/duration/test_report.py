import contextlib
import io
import unittest

from . import report


class Replay(unittest.TestCase):
    def setUp(self):
        self.rows = report.read(report.HERE)
        self.phase = self.rows[1]["phases"][1]

    def test_archive(self):
        report.check(self.rows)

    def test_no_control(self):
        self.rows.pop()
        with self.assertRaisesRegex(ValueError, "launch count"):
            report.check(self.rows)

    def test_control_must_hold_every_array(self):
        for item in self.rows[0]["phases"][0]["samples"]:
            item["positive"] = 999
        with self.assertRaisesRegex(ValueError, "control lost"):
            report.check(self.rows)

    def test_stock_miss_fails_even_if_all_replies_match(self):
        for row in self.rows:
            if row["arm"] == "stock":
                for phase in row["phases"]:
                    for item in phase["samples"]:
                        item.update(positive=0, retained=0)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(report.report(self.rows), 0)
            for i, item in enumerate(self.phase["samples"]):
                item.update(positive=1, retained=int(i > 0))
            self.assertEqual(report.report(self.rows), 1)

    def test_equal_count_new_operation(self):
        self.phase["samples"][2].update(advanced=1, same=999)
        with self.assertRaisesRegex(ValueError, "operation or array changed"):
            report.check(self.rows)

    def test_short_pause(self):
        a, b, c = self.phase["samples"]
        c["elapsed_ns"] = b["elapsed_ns"] + 1_999_999_999
        with self.assertRaisesRegex(ValueError, "short pause"):
            report.check(self.rows)

    def test_no_progress(self):
        self.phase["samples"][0]["advanced"] = 999
        with self.assertRaisesRegex(ValueError, "reuse"):
            report.check(self.rows)

    def test_missing_socket(self):
        self.phase["after"]["established"] -= 1
        with self.assertRaisesRegex(ValueError, "socket counts"):
            report.check(self.rows)

    def test_changed_library(self):
        self.rows[2]["library"] = self.rows[0]["library"]
        with self.assertRaisesRegex(ValueError, "inconsistent binaries"):
            report.check(self.rows)
