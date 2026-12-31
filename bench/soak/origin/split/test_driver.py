"""Exercise both sides of the driver handoff without opening a socket."""
from io import BytesIO
import json
from unittest import TestCase
from unittest.mock import patch

from . import driver

START = 10_000_000_000
DIGEST = "a" * 64
PLAN = dict(kind="start", plan_sha256=DIGEST, start_ns=START, seconds=3, rate=100)


class Driver(TestCase):
    def setUp(self):
        self.writer = BytesIO()
        self.clock = self.enterContext(patch.object(driver, "monotonic_ns"))
        self.clock.side_effect = [100, 103, START - 1, START + 3_123_456_789]

    def issue(self, plan=PLAN, stamp=None, port=8000):
        reply = dict(kind="stamp", stamp_ns=987) if stamp is None else stamp
        reader = BytesIO((json.dumps(reply) + "\n" + json.dumps(plan) + "\n").encode())
        driver.run(reader, self.writer, port)
        return [json.loads(line) for line in self.writer.getvalue().splitlines()]

    def test_handoff_preserves_counts_failures_and_late_cleanup(self):
        row = dict(checked=275, refused=20, failed=5)

        async def workload(traffic, seconds, *, start_ns):
            self.assertEqual((traffic.port, traffic.rate, seconds, start_ns), (8000, 100, 3, START))
            traffic.served, traffic.refused = 281, 30
            traffic.cut, traffic.reset = 32, 19
            traffic.completed = [14] * 19 + [9]
            traffic.errors.append("missed scheduled steady offers")
            traffic.record(row)

        with patch.object(driver.proxied.Traffic, "run", workload):
            ping, exchange, ready, tail, result = self.issue()
        self.assertEqual(ping, dict(kind="ping", send_ns=100))
        self.assertEqual(exchange, dict(kind="exchange", send_ns=100, receive_ns=103, stamp_ns=987))
        self.assertEqual(ready, dict(kind="ready", plan_sha256=DIGEST, accepted_ns=START - 1))
        self.assertEqual(tail, dict(kind="tail", plan_sha256=DIGEST, tail_ns=3_123_456_789))
        self.assertEqual(result, dict(kind="result", plan_sha256=DIGEST, offers=row,
                                      errors=["missed scheduled steady offers"], burst_checked=6,
                                      burst_refused=10, cut=32, resets=19, completed=[14] * 19 + [9]))

    def test_no_small_get_still_retains_turns_and_waits_until_cutoff(self):
        self.clock.side_effect = [100, 103, START - 1, START + 2_500_000_000, START + 3_000_000_000]

        async def failed(traffic, seconds, *, start_ns):
            traffic.record(dict(checked=0, refused=0, skipped=300))
            raise ValueError("no checked small GET")

        with patch.object(driver.proxied.Traffic, "run", failed), patch.object(driver, "sleep") as wait:
            *_, tail, result = self.issue()
        wait.assert_called_once_with(.5)
        self.assertEqual(tail["tail_ns"], 3_000_000_000)
        self.assertEqual(result["errors"], ["no checked small GET"])
        self.assertEqual(result["offers"]["skipped"], 300)

    def test_reject_invalid_start_before_running_lanes(self):
        with patch.object(driver.proxied.Traffic, "run") as workload:
            for changes in (dict(rate=200.0), dict(rate=400), dict(seconds=2), dict(seconds=601),
                            dict(kind="stamp"), dict(plan_sha256="g" * 64), dict(start_ns=START - 1)):
                self.clock.side_effect = [100, 103, START - 1]
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    self.issue(PLAN | changes)
            with self.assertRaises(ValueError):
                self.issue(port=0)
            self.clock.side_effect = [100, 103]
            with self.assertRaises(ValueError):
                self.issue(stamp=dict(kind="start", stamp_ns=987))
            workload.assert_not_called()
