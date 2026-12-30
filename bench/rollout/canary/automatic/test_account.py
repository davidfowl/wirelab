"""Challenge the stop boundary separately from what a downstream client sees."""
from concurrent.futures import Future
import json
import unittest
from unittest.mock import patch

from . import run

LOCAL = "local 0 - 200 12 0.000 -"
HEALTHY = "candidate 1 200 200 12 0.001 0.001"
MASKED = "fallback 1 502 200 12 0.001 0.001"
OFF = "local 1 - 200 12 0.000 -"


class BeforeStop(unittest.TestCase):
    def test_running_origin_and_monitor(self):
        run.check_before_stop(None, Future())

    def test_exit_and_monitor_are_independent(self):
        for code, reason in ((0, "pending"), (None, "fallback"), (-15, "deadline")):
            with self.subTest(code=code, reason=reason):
                future = Future()
                if reason != "pending":
                    future.set_result((reason, 123))
                with self.assertRaises(run.EarlyStop) as caught:
                    run.check_before_stop(code, future)
                self.assertEqual(caught.exception.observations, dict(origin_exit=code, monitor=reason))
                self.assertIn(f"origin_exit={code}, monitor={reason}", str(caught.exception))

    def test_monitor_error_reports_only_its_class(self):
        future = Future()
        future.set_exception(OSError("private detail"))
        with self.assertRaises(run.EarlyStop) as caught:
            run.check_before_stop(None, future)
        self.assertNotIn("private detail", str(caught.exception))
        with patch("sys.argv", ["run", "nginx", "app", "blood", "rattle", "verdict"]), \
                patch.object(run.Path, "read_bytes", return_value=b"fixture"), \
                patch.object(run, "run", side_effect=caught.exception), patch("builtins.print") as output:
            with self.assertRaises(run.EarlyStop):
                run.main()
        self.assertEqual(json.loads(output.call_args.args[0]),
                         dict(server="csharp", failed="EarlyStop", origin_exit=None, monitor="OSError"))


class Accounting(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(run, "COUNT", 2))
        self.rows = [LOCAL, HEALTHY, MASKED, MASKED, LOCAL, OFF]

    def test_two_before_observation(self):
        result = run.account(self.rows, [10, 20], 30)
        self.assertEqual(result["fallbacks"], 2)
        self.assertEqual(result["after_off_attempts"], 0)

    def test_last_request_races_monitor(self):
        # The client can start work after the monitor timestamp but
        # before the future signals completion. The edge must stay local.
        with self.assertRaisesRegex(ValueError, "post-stop"):
            run.account(self.rows, [10, 20], 20)
        self.rows[3] = OFF
        self.assertEqual(run.account(self.rows, [10, 20], 20)["fallbacks"], 1)

    def test_switch_off_before_helper_exit(self):
        with self.assertRaisesRegex(ValueError, "post-stop"):
            run.account(self.rows, [10, 20], 30, observed=15)
        self.rows[3] = OFF
        result = run.account(self.rows, [10, 20], 30, observed=15)
        self.assertEqual(result["first_failed_get_start_to_observed_off_us"], .005)
        self.assertEqual(result["first_failed_get_start_to_monitor_return_us"], .02)

    def test_status_only_would_pass(self):
        self.rows[-1] = MASKED
        self.assertTrue(all(line.split()[3] == "200" for line in self.rows))
        with self.assertRaisesRegex(ValueError, "rollback"):
            run.account(self.rows, [10, 20], 30)
