import gzip
import json
import unittest

from .check import check_tiers
from .records import join, read, SESSION, WATCH, WRITE
from .report import HERE, replay


class Records(unittest.TestCase):
    def setUp(self):
        root = HERE / "0"
        self.summary = gzip.decompress((root / "summary.txt.gz").read_bytes())
        self.csv = gzip.decompress((root / "time.csv.gz").read_bytes())
        self.launch = json.loads((root / "launch.json").read_text())
        self.cuts = self.launch["cuts"]

    def test_replay(self):
        self.assertEqual(len(replay(HERE)), 4)

    def test_changed_il_size(self):
        changed = self.summary.replace(b"IL size=2793", b"IL size=2792")
        with self.assertRaisesRegex(ValueError, "ambiguous focus"):
            join(self.csv, changed, self.cuts)

    def test_duplicate_join(self):
        row = next(x for x in self.summary.splitlines(True) if WATCH.encode() in x)
        with self.assertRaisesRegex(ValueError, "ambiguous focus"):
            join(self.csv, self.summary + row, self.cuts)

    def test_not_a_positional_join(self):
        reordered = b"".join(reversed(self.summary.splitlines(True)))
        self.assertEqual(join(self.csv, reordered, self.cuts), join(self.csv, self.summary, self.cuts))

    def test_missing_nonfocus(self):
        with self.assertRaisesRegex(ValueError, "unmatched records"):
            join(self.csv, self.summary.split(b"\n", 1)[1], self.cuts)

    def test_wrong_watch_copy(self):
        with self.assertRaisesRegex(ValueError, "identity"):
            read(HERE, 3, self.launch["ids"])

    def test_wrong_target(self):
        events = join(self.csv, self.summary, self.cuts)[2]
        events[WATCH], events[SESSION] = events[SESSION], events[WATCH]
        with self.assertRaisesRegex(ValueError, "startup tier"):
            check_tiers(3, events)

    def test_extra_optimized_entry(self):
        events = join(self.csv, self.summary, self.cuts)[2]
        events[WATCH][0] = (0, "FullOpts", 1026, 1)
        with self.assertRaisesRegex(ValueError, "compiled again"):
            check_tiers(3, events)

    def test_midrow_excluded(self):
        cuts = self.cuts.copy()
        cuts[0] -= 1
        before = join(self.csv, self.summary, self.cuts)
        after = join(self.csv, self.summary, cuts)
        self.assertEqual(after[0][0], before[0][0] - 1)
        self.assertEqual(before[2][WRITE], after[2][WRITE])

    def test_clock_not_authenticated(self):
        changed = self.csv.replace(b"114657114", b"114657115")
        observed = join(changed, self.summary, self.cuts)[2][WATCH][1]
        self.assertEqual(observed[3], 114657115)
