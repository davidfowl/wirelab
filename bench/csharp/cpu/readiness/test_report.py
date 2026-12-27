import io
from pathlib import Path
import unittest

from .report import check, read, summarize


class Replay(unittest.TestCase):
    def setUp(self):
        self.lines = Path(__file__).with_name("runs.csv").read_text().splitlines()

    def edit(self, line, **changes):
        fields = self.lines[line].split(",")
        for key, value in changes.items():
            fields[self.lines[0].split(",").index(key)] = str(value)
        self.lines[line] = ",".join(fields)

    def replay(self):
        return list(summarize(read(io.StringIO("\n".join(self.lines)))))

    def test_checked_capture(self):
        stats = self.replay()
        check(stats)
        self.assertEqual(60, sum(row[4] for row in stats))
        self.assertEqual(4, sum(row[5] for row in stats[:2]))

    def test_order(self):
        self.lines[1], self.lines[2] = self.lines[2], self.lines[1]
        with self.assertRaises(ValueError):
            self.replay()

    def test_loss(self):
        self.lines.pop()
        with self.assertRaises(ValueError):
            self.replay()

    def test_clocks_and_counts(self):
        for field, value in [("ready_ns", 0), ("resume_ns", 1), ("handler_ns", 1),
                             ("verified_ns", 1), ("release_ns", 499999999),
                             ("completed", 5), ("max_workers", 2)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.edit(1, **{field: value})
                self.replay()
            self.setUp()

    def test_blind(self):
        self.edit(2, ready_ns=1)
        with self.assertRaises(ValueError):
            self.replay()

    def test_late_release_does_not_extend_window(self):
        self.edit(1, verified_ns=500000001, release_ns=501000000)
        changed = self.replay()
        self.assertEqual((2, 3, 3), changed[0][5:8])
        check(changed)  # Default sync is descriptive.

    def test_controls(self):
        self.edit(3, verified_ns=500000001)
        with self.assertRaisesRegex(ValueError, "missed"):
            check(self.replay())
        self.setUp()
        self.edit(7, release_ns=600000000)
        with self.assertRaisesRegex(ValueError, "inconclusive"):
            check(self.replay())

    def test_missing_observation(self):
        for i, line in enumerate(self.lines):
            if ",limited,sync,observe," in line:
                self.edit(i, ready_ns=-1)
        with self.assertRaisesRegex(ValueError, "inconclusive"):
            check(self.replay())
