"""What could an EOF-only or a metrics-only check miss?"""
from pathlib import Path
import unittest

from .run import check


class Dispatch(unittest.TestCase):
    rows = Path(__file__).with_name("queue.csv").read_text().splitlines()

    def test_recorded(self):
        check(self.rows)

    def test_schedule(self):
        for rows in (self.rows[:-1], self.rows + self.rows[-1:], self.rows[:1] + self.rows[2:] + self.rows[1:2]):
            with self.assertRaises(ValueError):
                check(rows)

    def test_observations(self):
        # Substituting an observed control can preserve both the metric and wire.
        for prefix, change in (
            ("guarded,abort,", {7: "1", 8: "1"}),
            ("guarded,late,", {7: "0", 8: "0"}),
            ("guarded,expire,", {5: "65536"}),
            ("guarded,drain,", {6: "0"}),
            ("guarded,elapsed,65536,90000000,", {7: "1", 9: "Completed", 11: "ok"}),
            ("no-token,abort,", {7: "0", 8: "0"}),
            ("no-clock,elapsed,65535,", {7: "0", 9: "BodyTimeout", 11: "empty"}),
        ):
            with self.subTest(case=prefix):
                rows = self.rows.copy()
                index, = (i for i, line in enumerate(rows) if line.startswith(prefix))
                fields = rows[index].split(",")
                for offset, value in change.items():
                    fields[offset] = value
                rows[index] = ",".join(fields)
                with self.assertRaises(ValueError):
                    check(rows)
