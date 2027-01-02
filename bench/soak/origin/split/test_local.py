"""Replay a synthetic shared-VM observation without starting any processes."""
from contextlib import contextmanager, nullcontext, redirect_stderr
from io import BytesIO, StringIO
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import call, patch

from .. import resources, test_trial, trial
from . import application, host


class Local(TestCase):
    def test_no_diagnostic_on_success_or_interrupted_drive(self):
        with patch.object(application, "counter") as counter:
            record = dict(identity={}, counter_sha256="digest")
            with host.local_observer(nullcontext(), "Counter.dll", record):
                pass
            with self.assertRaisesRegex(ValueError, "drive failed"), \
                    host.local_observer(nullcontext(), "Counter.dll", record):
                raise ValueError("drive failed")
            counter.assert_not_called()

    def test_late_observer_failure_retains_one_unscored_counter(self):
        failure = ValueError("incomplete resource observation")

        @contextmanager
        def observer(*args, **kwargs):
            yield dict(sample=dict(listener=1))
            raise failure

        def stub(module, name, value):
            return self.enterContext(patch.object(module, name, return_value=value))

        root = Path.cwd()
        args = SimpleNamespace(local_resources=True, control=False, origin_group=root, output=root,
                               nginx="nginx", counter="Counter.dll", counter_digest="digest")
        identity = dict(pid=7, group_inode=root.stat().st_ino)
        stub(host.admission, "origin_server", nullcontext((8100, 7)))
        stub(host.proxied, "origin_identity", identity)
        stub(host.proxied, "recorded_edge", nullcontext((8080, None, root / "log")))
        stub(host, "connection", nullcontext((None, None)))
        stub(host, "prepare", (dict(origin_start_ns=1), "plan"))
        stub(host.proxy, "snapshot", {})
        stub(host.recovery, "baseline", dict(listener=1))
        stub(application, "observe", nullcontext())
        stub(host, "drive", dict(attempted=1))
        stub(host.capacity, "logged", None)
        self.enterContext(patch.object(resources, "observing", observer))
        read = call(args.counter, identity, args.counter_digest)
        for local, final in ((True, dict(allocated=42)), (True, ValueError("identity changed")), (False, None)):
            result = {}
            args.local_resources = local
            with self.subTest(local=local, final=final), \
                    patch.object(application, "counter", side_effect=[{}, final]) as counter:
                with self.assertRaises(ValueError) as caught:
                    host.capture(args, dict(server="C#"), None, result, None)
                self.assertIs(caught.exception, failure)
                record = result["application"]
                self.assertNotIn("after", record)
                self.assertEqual(counter.call_args_list, [read, read] if local else [read])
                if not local:
                    self.assertNotIn("diagnostic_after", record)
                elif isinstance(final, Exception):
                    self.assertEqual(record["diagnostic_error"], "ValueError")
                else:
                    self.assertEqual(record["diagnostic_after"], final)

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

    def shared_trial(self):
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
        return fixture, expected, closing

    def test_shared_vm_is_never_a_service_pass(self):
        fixture, expected, closing = self.shared_trial()
        record = fixture.summary["application"]
        end = record["after"]["ended_ns"]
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

    def test_snapshots_cover_every_boundary_and_recovery(self):
        fixture, expected, closing = self.shared_trial()
        limit = 176 << 10
        for row in [*fixture.rows, closing]:
            row["rollup"] = dict(rss_kib=limit, began_ns=row["began_ns"], ended_ns=row["ended_ns"])
        fixture.summary["opening"]["sample"] = resources.opening(fixture.header, *fixture.rows[:2])
        self.assertEqual(trial.status(fixture.score(expected)), 3)
        for row in (fixture.rows[3], closing):
            with patch.dict(row["rollup"], rss_kib=limit + 1):
                self.assertEqual(trial.status(fixture.score(expected)), 1)
            with patch.dict(row["rollup"], ended_ns=row["ended_ns"] + 1), self.assertRaises(ValueError):
                fixture.score(expected)
            with patch.dict(row), self.assertRaisesRegex(ValueError, "coverage"):
                del row["rollup"]
                fixture.score(expected)

    def test_rc12_policy_bound_to_plan_and_recovery(self):
        fixture, expected, closing = self.shared_trial()
        expected["candidate"]["revision"] = trial.RC12
        # Use the actual planner. Keep the fixture's two-window clock.
        schedule = json.loads(fixture.plan.read_text())
        fields = {k: schedule[k] for k in ("driver_start_ns", "origin_start_ns", "uncertainty_ns", "clock_exchange")}
        args = SimpleNamespace(local_resources=True, control=False, stress=False, rate=200, counter=True,
                               counter_digest=schedule["counter_sha256"], drift_ppb=500, error_ns=100)
        replies = [dict(send_ns=1), dict(send_ns=1, stamp_ns=2, receive_ns=3)]
        fixture.plan = fixture.plan.with_name("rc12.json")
        with (patch.object(host, "receive", side_effect=replies), patch.object(host, "monotonic_ns", return_value=2),
              patch.object(host.calibration, "schedule", return_value=fields)):
            plan, digest = host.prepare(None, BytesIO(), args, expected, fixture.plan)
        self.assertEqual(plan["rss_policy"], trial.RC12_RSS)
        for record in (fixture.header, fixture.summary, fixture.batch):
            record["plan_sha256"] = digest
        for row in [*fixture.rows, closing]:
            row["rollup"] = dict(rss_kib=12345, began_ns=row["began_ns"], ended_ns=row["ended_ns"])
        fixture.summary["opening"]["sample"] = resources.opening(fixture.header, *fixture.rows[:2])
        limit = 176 << 10
        fixture.rows[-1]["hwm_kib"] = limit
        closing["hwm_kib"] = limit - 16
        closing["rollup"]["rss_kib"] = limit
        result = fixture.score(expected)
        self.assertEqual(trial.status(result), 3)
        self.assertEqual(result["rss_policy"], trial.RC12_RSS)
        self.assertEqual(result["hwm_drops_kib"], [16])
        self.assertEqual(result["hwm_kib"], limit - 16)
        self.assertEqual((result["max_hwm_kib"], result["max_rollup_kib"]), (limit, limit))
        # The standalone reader has no closing record. It cannot score this plan.
        args = ["resources", "C#", str(fixture.samples), "--plan", str(fixture.plan),
                "--start-ns", str(plan["origin_start_ns"]), "--uncertainty-ns", str(plan["uncertainty_ns"])]
        with patch("sys.argv", args), redirect_stderr(StringIO()) as stderr, self.assertRaises(SystemExit):
            resources.main()
        self.assertIn("recovery record", stderr.getvalue())
        raw = fixture.plan.read_bytes()
        fixture.plan.write_text(json.dumps({k: v for k, v in plan.items() if k != "rss_policy"}))
        with self.assertRaisesRegex(ValueError, "traffic differs"):
            fixture.score(expected)
        fixture.plan.write_bytes(raw)
        for row in (fixture.rows[3], closing):
            for target in ("rollup", "hwm"):
                with self.subTest(target=target), patch.dict(row), patch.dict(row["rollup"]):
                    if target == "rollup":
                        row["rollup"]["rss_kib"] = limit + 1
                    else:
                        row["hwm_kib"] = limit + 1
                    self.assertEqual(trial.status(fixture.score(expected)), 1)
        with patch.dict(closing), self.assertRaisesRegex(ValueError, "page-table"):
            del closing["rollup"]
            fixture.score(expected)
        for row in [*fixture.rows, closing]:
            del row["rollup"]
        with self.assertRaisesRegex(ValueError, "page-table"):
            fixture.score(expected)
        for change in (dict(rss_policy="other"), dict(candidate=dict(revision="b" * 40)),
                       dict(local_resources=False)):
            fixture.plan.write_text(json.dumps(plan | change))
            with self.assertRaisesRegex(ValueError, "RSS policy"):
                trial.read_plan(fixture.plan)

    def test_two_clocks_cannot_claim_local_placement(self):
        fixture = test_trial.Trial()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.split_candidate(local_resources=True)
        with self.assertRaisesRegex(ValueError, "local clock"):
            trial.read_plan(fixture.plan)
