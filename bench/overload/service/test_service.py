"""Distinguish prompt refusal, stalled lanes and completed responses."""
from pathlib import Path
from unittest import TestCase

from .report import check_waiter, progress, replay


def window(counts):
    return dict(served=counts, successful=sum(counts), min_lane=min(counts), offered=80)


class Service(TestCase):
    def test_waiter_must_actually_wait(self):
        # A callback counter alone would accept this impossible 100 µs bound.
        row = dict(status=200, owners=8, connect_send_us=45, queue_wait_us=200_010,
                   service_upper_us=100, total_us=200_155, age_upper_us=210_000)
        with self.assertRaisesRegex(ValueError, "too soon"):
            check_waiter("paced", row)
        check_waiter("paced", dict(row, service_upper_us=8000, total_us=208_055))
        with self.assertRaisesRegex(ValueError, "unconfirmed"):
            check_waiter("paced", dict(row, status=503))

    def test_one_stranded_lane(self):
        first = window([1] * 8)
        seven = window([0] + [10] * 7)
        totals, gap = progress([first, seven, seven, seven, first])
        self.assertEqual((min(totals), gap), (2, 3))
        with self.assertRaisesRegex(ValueError, "lane counts"):
            progress([dict(seven, successful=71)])

    def test_fast_refusal_earns_no_service(self):
        refused = dict(window([0] * 8), p99_us=120, refused=80)
        self.assertEqual(progress([refused] * 75), ([0] * 8, 75))

    def test_recorded_service(self):
        phases = replay(Path(__file__).with_name("results"))
        sustained = [p for p in phases if p["phase"] == "sustained"]
        self.assertEqual(len(sustained), 12)
        # Both the positive examples and the all-rejection control are
        # intentional. Retain even the phases that failed to recover.
        for row in sustained:
            if row["mode"] == "adaptive":
                self.assertEqual(row["successful"], 0)
                self.assertIsNone(row["success_p99_us"])
            else:
                self.assertGreater(row["min_lane"], 0)
