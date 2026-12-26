"""Check the archived Linux observations and the limits of the join."""
import unittest
from unittest.mock import patch

from ..blood_busy import report as busy
from ..blood_timing.replay import Event, events
from ..receipt_order import delayed
from ..receive_stamps import run as receiver
from . import report
from .run import schedule


class BloodReceipt(unittest.TestCase):
    def launch(self, number):
        return list(busy.launches(report.ARCHIVE, schedule))[number - 1]

    def test_saved(self):
        rows = report.replay(report.ARCHIVE)
        self.assertEqual(busy.render(rows), (report.HERE / "summary.csv").read_text())
        self.assertEqual(sum(r["replies"] for r in rows), 6437)
        regular = [r for r in rows if r["repeat"]]
        self.assertEqual(len(regular), 16)
        self.assertEqual(sum(r["failed"] for r in regular), 2)
        self.assertEqual(sum(r["unattempted"] for r in regular), 42)
        self.assertTrue(all(r["waiter_ms"] > 0 for r in rows))
        self.assertEqual([r["loss_order"] for r in rows if r["failed"]],
                         ["3/14 unknown", "4/24 after verification",
                          "0/1 after verification", "0/2 before stamp"])

    def test_reset_window(self):
        trace, row = self.launch(5)
        [p], orders = report.analyze(trace, row)
        client = trace["clients"][3]
        self.assertIn("ConnectionResetError", client["failure"]["error"])
        self.assertEqual(orders, [])
        self.assertEqual(p["next"] - p["start"], 40503945)
        self.assertEqual(client["sent"][-1] - p["start"], 106209145)

    def test_read_delay_is_required(self):
        trace, row = self.launch(19)
        trace["read_holds"].popitem()
        with self.assertRaisesRegex(ValueError, "delayed readers"):
            report.analyze(trace, row)

    def test_recheck_inside_read_delay(self):
        trace, row = self.launch(19)
        [p], [(_, times)] = report.analyze(trace, row)
        before, after = trace["read_holds"][str(p["port"])]
        selected, retired = times[-2:]
        self.assertLess(before, selected)
        self.assertLess(retired, p["lo"])
        self.assertLess(p["hi"], after)

    def test_stamp_before_read(self):
        trace, row = self.launch(11)
        [p], _ = report.analyze(trace, row)
        # Inside the client interval, but earlier than the worker read.
        trace["packets"][str(p["port"])][p["number"]] -= 30000
        with self.assertRaisesRegex(ValueError, "stamp before worker"):
            report.analyze(trace, row)

    def test_later_input_prevents_join(self):
        trace, row = self.launch(11)
        [p], _ = report.analyze(trace, row)
        own = events(trace["events"])[p["port"]]
        self.assertIsNotNone(report.recheck(own, p))
        # A later retirement after the worker started the failed request
        # cannot explain the time between the previous reply and this GET.
        late = p["next"] + 1
        own = own[:-4] + [Event(late, "read", 37), Event(late + 1, "idle", 0),
                         Event(late + 110000000, "selected", late + 1),
                         Event(late + 110000001, "retire", late + 1),
                         Event(late + 110000002, "leave", 0)]
        self.assertIsNone(report.recheck(own, p))

    def test_original_driver_signature(self):
        # The .NET delayed control injects a fixed-signature busy driver.
        with patch.object(receiver.idle_slots, "busy", autospec=delayed.hold) as driver:
            trace = {}
            receiver.observed(42, 8, trace=trace, split=True)
            driver.assert_called_once_with(42, 8, trace=trace, split=True)
