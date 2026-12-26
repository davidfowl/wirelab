"""Guard the first refund, schedule, and the relationship to native evidence."""
import unittest

from .capture import HERE, FIXED, LARGEST
from .replay import projected, records, replay, verify


class Parked(unittest.TestCase):
    def setUp(self):
        self.rows = records(HERE / "first.jsonl")

    def test_projected_readings(self):
        pins = replay(self.rows, proof=projected())
        results = verify(HERE / "current", pins["Rattle"][0])
        self.assertEqual([r["served"] for r in results], [324, 324])
        self.assertEqual([r["cold_miss"] for r in results], [1, 1])
        self.assertEqual([r["over_plan"] for r in results], [1, 0])

    def test_reverse(self):
        pins = replay(self.rows)
        reverse = records(HERE / "review.jsonl")
        self.assertEqual(replay(reverse, reverse=True, proof=projected()), pins)
        results = verify(HERE / "current-review", pins["Rattle"][0], reverse=True)
        self.assertEqual([r["served"] for r in results], [324, 324])
        self.assertEqual([r["cold_miss"] for r in results], [1, 1])
        self.assertEqual([r["over_plan"] for r in results], [0, 0])

    def test_client_continuity(self):
        for index in (1, 2):
            rows = records(HERE / "review.jsonl")
            rows[index]["client"][0][index] = rows[index - 1]["client"][1][index] - 1
            with self.assertRaisesRegex(ValueError, "client counter reversed"):
                replay(rows, reverse=True)

    def test_correct_end_cannot_hide_wrong_first_refund(self):
        self.rows[2]["free"][-2] = LARGEST
        with self.assertRaisesRegex(ValueError, "credit"):
            replay(self.rows)

    def test_refused_byte_leaks(self):
        self.rows[3]["free"][3] = 1
        with self.assertRaisesRegex(ValueError, "credit"):
            replay(self.rows)

    def test_parked_fixed_missing(self):
        self.rows[0]["free"][4] = FIXED
        with self.assertRaisesRegex(ValueError, "credit"):
            replay(self.rows)

    def test_replace_worker_count(self):
        self.rows[2]["workers"] = 4
        with self.assertRaisesRegex(ValueError, "schedule"):
            replay(self.rows)

    def test_changed_binary(self):
        self.rows[3]["hashes"][0] = "f" * 64
        with self.assertRaisesRegex(ValueError, "changed adapter"):
            replay(self.rows)

    def test_wrong_payload(self):
        self.rows[5]["sums"]["chunks"] = self.rows[5]["sums"]["fixed"]
        with self.assertRaisesRegex(ValueError, "collected bodies"):
            replay(self.rows)

    def test_reversed_reader_wait(self):
        self.rows[6]["client"][1][2] = 0
        with self.assertRaisesRegex(ValueError, "clocks"):
            replay(self.rows)
