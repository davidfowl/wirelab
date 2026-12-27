import unittest

from .replay import HERE, PER_PERIOD, account, verify


class Offers(unittest.TestCase):
    # 511 full 8 KiB reads plus a parked attempt. The first 8 KiB
    # arrived via the reader buffer. Growth on the park went unused.
    complete = "slots 1 4194304 512 4194304 4186112 1 1 8 1 8192"

    def test_park(self):
        result = account([self.complete] * PER_PERIOD, "fixed")
        self.assertEqual(result["unused"], PER_PERIOD)
        self.assertEqual(result["offered"] - result["used"], 8192 * PER_PERIOD)

    def test_inconsistent_trace(self):
        for field, value, reason in (
            (1, 0, "framing order"),
            (2, 4194303, "capacity"),
            (2, 8388608, "capacity"),
            (8, 10, "attempt counts"),
            (4, 4194303, "offer bounds"),
            (5, 4186113, "decoded byte"),
            (7, 2, "attempt counts"),
            (8, 0, "attempt counts"),
            (9, 2, "attempt counts"),
            (10, 8191, "decoded byte"),
        ):
            changed = self.complete.split()
            changed[field] = str(value)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, reason):
                account([" ".join(changed)] + [self.complete] * (PER_PERIOD - 1), "fixed")

    def test_short_read_cannot_fill_offer(self):
        line = "slots 0 4194304 511 4186112 4186112 1 0 8 0 8192"
        with self.assertRaisesRegex(ValueError, "unused bytes"):
            account([line] * PER_PERIOD, "chunks")

    def test_no_direct_reads(self):
        line = "slots 1 4194304 0 0 0 0 0 0 0 4194304"
        with self.assertRaisesRegex(ValueError, "decoded byte"):
            account([line] * PER_PERIOD, "fixed")

    def test_missing_upload(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            account([self.complete] * (PER_PERIOD - 1), "fixed")

    def test_pinned(self):
        rows = verify(HERE / "runs")
        self.assertEqual(sum(r.get("served", 0) for r in rows), 12 * 324)
        self.assertEqual(sum("period" in r for r in rows), 12)
