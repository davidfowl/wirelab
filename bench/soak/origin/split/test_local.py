"""Replay a synthetic shared-VM observation without starting any processes."""
from contextlib import redirect_stderr
from io import StringIO
import json
from unittest import TestCase
from unittest.mock import patch

from .. import resources, test_trial, trial
from . import application, host


class Local(TestCase):
    def test_shared_clock_and_launch_options(self):
        args = ["host", "--local-resources", "--records", "records", "--revision", "rev",
                "--nginx", "nginx", "--language", "dotnet", "--root", "left", "--archive", "zip",
                "--counter", "Counter.dll", "--origin-group", "group", "--rate", "200", "--output", "results"]
        with patch.object(host, "measure") as measure, patch.object(host.sys, "argv", args):
            host.main()
            options, = measure.call_args.args
            self.assertTrue(options.local_resources)
            self.assertFalse(options.control)
            self.assertEqual(options.drift_ppb, 1)
            self.assertGreater(options.error_ns, 0)
        for flags in (["--drift-ppb", "1"], ["--error-ns", "1"], ["--control"]):
            with self.subTest(flags=flags), patch.object(host.sys, "argv", args + flags), \
                    redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failure:
                host.main()
            self.assertEqual(failure.exception.code, 2)

    def test_shared_vm_is_never_a_service_pass(self):
        # Reuse the archive trial's two-window fixture on a single clock.
        fixture = test_trial.Trial()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        plan = json.loads(fixture.plan.read_bytes())
        start = plan["origin_start_ns"]
        stamp = fixture.exchange["stamp_ns"]
        fixture.exchange.update(send_ns=stamp - 1, receive_ns=stamp + 1)
        fixture.offers.update(start_ns=start, ready_ns=start + test_trial.MS)
        expected, _ = fixture.split_candidate(local_resources=True, driver_start_ns=start,
                                               clock_exchange=fixture.exchange)
        record = fixture.summary["application"]
        end = record["after"]["ended_ns"]
        closing = record["closing"] = dict(fixture.rows[-1], began_ns=end, ended_ns=end + 1)
        result = fixture.score(expected)
        self.assertTrue(result["local_resources"])
        self.assertEqual(trial.status(result), 3)
        self.assertTrue(application.review(fixture.plan.parent)["local_resources"])
        with patch.dict(closing, peak_bytes=resources.PEAK_BYTES + 1):
            self.assertEqual(trial.status(fixture.score(expected)), 1)
        with patch.dict(fixture.summary, errors=["missed scheduled steady offers"]):
            self.assertEqual(trial.status(fixture.score(expected)), 1)
        with patch.dict(closing, began_ns=end - 1), self.assertRaises(ValueError):
            fixture.score(expected)
        with patch.dict(closing, cpu=dict(closing["cpu"], usage_usec=0)), self.assertRaises(ValueError):
            fixture.score(expected)
        fixture.rows[-1]["cpu"]["usage_usec"] += 1
        self.assertEqual(trial.status(fixture.score(expected)), 2)
        del record["closing"]
        with self.assertRaises(ValueError):
            fixture.score(expected)

    def test_two_clocks_cannot_claim_local_placement(self):
        fixture = test_trial.Trial()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.split_candidate(local_resources=True)
        with self.assertRaisesRegex(ValueError, "local clock"):
            trial.read_plan(fixture.plan)
