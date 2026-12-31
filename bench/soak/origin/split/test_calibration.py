"""Exercise both signs of clock offset without sending traffic."""
from unittest import TestCase
from unittest.mock import patch

from .. import clock, resources
from ..replay import SECOND
from . import calibration


class Calibration(TestCase):
    def setUp(self):
        self.now = 5 * SECOND
        self.enterContext(patch.object(calibration, "monotonic_ns", return_value=self.now))
        self.exchange = dict(send_ns=9 * SECOND - 5, stamp_ns=SECOND, receive_ns=9 * SECOND,
                             drift_ppb=1, error_ns=2)

    def test_asymmetric_endpoints_and_setup_drift(self):
        # Four seconds passed since the origin stamp. One more for
        # startup plus ten minutes of traffic gives 605 ns at 1 ppb.
        plan = calibration.schedule(self.exchange, SECOND)
        driver = plan["driver_start_ns"]
        self.assertEqual(driver, 14 * SECOND - 3)
        low, high = clock.bounds(self.exchange, driver)
        offset = -8 * SECOND
        self.assertEqual((low, high), (offset - 607, offset + 613))
        self.assertEqual(plan["origin_start_ns"], self.now + SECOND)
        self.assertEqual(plan["uncertainty_ns"], 610)
        clock.check(plan)
        with self.assertRaisesRegex(ValueError, "too small"):
            clock.check(dict(plan, uncertainty_ns=609))

    def test_odd_radius_positive_offset_and_zero_roundtrip(self):
        for span in (0, 1, 2, 3):
            sample = dict(self.exchange, send_ns=50, receive_ns=50 + span, drift_ppb=0, error_ns=0)
            plan = calibration.schedule(sample, SECOND)
            self.assertEqual(plan["origin_start_ns"], self.now + SECOND)
            self.assertEqual(plan["uncertainty_ns"], (span + 1) // 2)
            clock.check(plan)

    def test_reject_invalid_or_unusable_schedule(self):
        for change in (dict(error_ns=resources.WINDOW // 2), dict(stamp_ns=self.now + 1),
                       dict(drift_ppb=SECOND), dict(receive_ns=0), dict(send_ns=True)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                calibration.schedule(self.exchange | change, SECOND)
        for lead in (None, True, 0, -1, resources.LEAD):
            with self.subTest(lead=lead), self.assertRaises(ValueError):
                calibration.schedule(self.exchange, lead)

    def test_acknowledgments_have_to_fit_both_clocks(self):
        plan = calibration.schedule(self.exchange, SECOND)
        driver = plan["driver_start_ns"]
        earliest = plan["origin_start_ns"] - plan["uncertainty_ns"]
        accepted = earliest - 1
        receipt = dict(sample=dict(ended_ns=accepted), accepted_ns=accepted, driver_accepted_ns=driver - 1)
        calibration.check_opening(plan, receipt)
        _, high = clock.bounds(self.exchange, driver)
        calibration.check_opening(plan, dict(receipt, driver_accepted_ns=accepted - high))
        for change in (dict(driver_accepted_ns=accepted - high - 1), dict(driver_accepted_ns=driver),
                       dict(driver_accepted_ns=True), dict(accepted_ns=earliest),
                       dict(sample=dict(ended_ns=accepted + 1)), dict(sample=dict(ended_ns=SECOND))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                calibration.check_opening(plan, receipt | change)
