"""Join two synthetic clock windows without starting the driver or an origin."""
from contextlib import contextmanager, nullcontext, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from unittest.mock import AsyncMock, patch

from tests.library.outcomes import OUTCOMES

from . import demand, proxied, replay, resources, trial
from .test_continuous import MS, summary, uninterrupted
from .test_limits import SyntheticOrigin
from .test_resources import ERROR, START


class Trial(SyntheticOrigin):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(demand, "PERIODS", 2))
        self.plan = self.proc.parent / "plan.json"
        self.traffic = self.proc.parent / "traffic.jsonl"
        self.samples = self.proc.parent / "samples.jsonl"
        start = 10 * resources.SECOND
        app = {"Probe.dll": "c" * 64, "Http11.dll": "d" * 64}
        self.plan.write_text(json.dumps(dict(server="C#", rate=200, driver_start_ns=start,
                                             origin_start_ns=START, uncertainty_ns=ERROR,
                                             nginx="a" * 64, template="b" * 64, app=app)))
        digest = sha256(self.plan.read_bytes()).hexdigest()
        self.header = dict(server="C#", start_ns=START, uncertainty_ns=ERROR, plan_sha256=digest)
        base = self.sample()
        self.rows = [dict(base, began_ns=0, ended_ns=1)]
        for i, (early, late) in enumerate(resources.schedule(START, ERROR)):
            for instant in (early - 1, late):
                cpu = base["cpu"].copy()
                cpu["usage_usec"] += i * resources.CPU_US
                self.rows.append(dict(base, cpu=cpu, began_ns=instant, ended_ns=instant + 1))
        identity = {k: base["identity"][k] for k in ("pid", "start_ticks", "group_inode")}
        self.offers = dict(uninterrupted(), start_ns=start, ready_ns=start + MS)
        self.batch = dict(server="C#", plan_sha256=digest, origin_identity=identity, offers=self.offers)
        self.summary = dict(summary(self.offers), plan_sha256=digest, app=app, origin_identity=identity)

    def score(self):
        self.traffic.write_text(json.dumps(self.batch) + "\n" + json.dumps(self.summary) + "\n")
        self.samples.write_text("".join(json.dumps(row) + "\n" for row in [self.header, *self.rows]))
        return trial.score(self.plan, self.traffic, self.samples)

    def test_plan_requires_a_matching_report(self):
        totals = dict.fromkeys((*OUTCOMES, "HandlerTimeout"), 0)
        totals["Completed"] = self.summary["checked"] + self.summary["burst_checked"] + 3
        self.summary["outcomes"] = totals
        with self.assertRaisesRegex(ValueError, "differ from the plan"):
            self.score()
        plan = json.loads(self.plan.read_bytes())
        self.plan.write_text(json.dumps(dict(plan, collect_outcomes=1)))
        with self.assertRaisesRegex(ValueError, "boolean"):
            trial.read_plan(self.plan)
        self.plan.write_text(json.dumps(dict(plan, collect_outcomes=True)))
        digest = sha256(self.plan.read_bytes()).hexdigest()
        for row in (self.header, self.summary, self.batch):
            row["plan_sha256"] = digest
        self.assertEqual(self.score()["outcomes"], totals)
        self.summary["drained"] = False
        with self.assertRaisesRegex(ValueError, "drain"):
            self.score()
        self.summary["drained"] = True
        del self.summary["outcomes"]
        with self.assertRaisesRegex(ValueError, "differ from the plan"):
            self.score()

    def test_old_archive_cannot_opt_into_unverified_arguments(self):
        args = ["64", "33554432"]
        expected = dict(candidate=dict(route_args=args))
        trial.check_candidate(expected, expected)
        for change in (dict(collect_outcomes=True), dict(outcomes={})):
            with self.assertRaisesRegex(ValueError, "did not verify"):
                trial.check_candidate(expected | change, expected)
        expected["candidate"]["outcome_args"] = [*args, "--outcomes"]
        trial.check_candidate(dict(expected, collect_outcomes=True), expected)

    def test_align_windows_despite_different_clock_origins(self):
        result = self.score()
        self.assertEqual(trial.status(result), 0)
        self.assertEqual([(w["traffic"]["window"], w["cpu"]["window"]) for w in result["windows"]],
                         [(0, 1), (1, 2)])

    def test_second_window_overrun_and_uncertainty(self):
        self.rows[-1]["cpu"]["usage_usec"] += 1
        result = self.score()
        self.assertEqual(result["uncertain_windows"], [2])
        self.assertEqual(trial.status(result), 2)
        self.rows[-2]["cpu"]["usage_usec"] += 1
        result = self.score()
        self.assertEqual(result["misses"], ["window 2 over CPU budget"])
        self.assertEqual(result["windows"][1]["cpu"]["lower_usage_usec"], resources.CPU_US + 1)
        self.assertEqual(trial.status(result), 1)

    def test_both_misses_belong_to_the_second_interval(self):
        # The first interval stays under budget by the same microsecond.
        for index in (3, 4):
            self.rows[index]["cpu"]["usage_usec"] -= 1
        for turn in self.offers["lanes"][0]["turns"][300:361]:
            turn[3] += 91 * MS
        with self.assertRaisesRegex(ValueError, "timing mismatch"):
            self.score()
        self.summary["timing"] = replay.check(self.offers)
        result = self.score()
        first, second = result["windows"]
        self.assertEqual(first["traffic"]["due_to_check_p99_ns"], 10 * MS)
        self.assertEqual(second["traffic"]["due_to_check_p99_ns"], 101 * MS)
        self.assertEqual(second["cpu"]["lower_usage_usec"], resources.CPU_US + 1)
        self.assertEqual(result["steady_offer_issues"], ["window 1: mixed p99 over budget or absent"])
        self.assertEqual(result["misses"], ["window 2 over CPU budget"])

    def test_driver_miss_dominates_uncertainty(self):
        self.summary["drained"] = False
        self.rows[-1]["cpu"]["usage_usec"] += 1
        result = self.score()
        self.assertIn("shutdown did not complete", result["steady_offer_issues"])
        self.assertEqual(trial.status(result), 1)

    def test_different_schedule_host_or_inputs(self):
        for row, keys in ((self.offers, ("start_ns",)), (self.header, ("start_ns", "uncertainty_ns")),
                          (self.summary["origin_identity"], ("pid", "start_ticks", "group_inode"))):
            for key in keys:
                with self.subTest(key=key), patch.dict(row, {key: row[key] + 1}), self.assertRaises(ValueError):
                    self.score()
        for row, keys in ((self.header, ("plan_sha256",)), (self.summary, ("plan_sha256", "nginx", "template")),
                          (self.summary["app"], ("Probe.dll", "Http11.dll"))):
            for key in keys:
                with self.subTest(key=key), patch.dict(row, {key: "f" * 64}), self.assertRaises(ValueError):
                    self.score()

    def test_missing_identity_or_last_sample(self):
        with patch.dict(self.summary), self.assertRaises(ValueError):
            del self.summary["origin_identity"]
            self.score()
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.score()

    def test_mixed_batch_or_one_window_shift(self):
        with patch.dict(self.batch, origin_identity=dict(self.batch["origin_identity"], pid=17)):
            with self.assertRaises(ValueError):
                self.score()
        self.header["start_ns"] += resources.WINDOW
        for sample in self.rows:
            sample["began_ns"] += resources.WINDOW
            sample["ended_ns"] += resources.WINDOW
        with self.assertRaises(ValueError):
            self.score()

    def test_decline_loopback_with_two_clocks_or_changed_inputs_before_launch(self):
        nginx = self.proc.parent / "nginx"
        nginx.write_bytes(b"proxy")
        for name in ("Probe.dll", "Http11.dll", "soak"):
            (self.proc.parent / name).write_bytes(name.encode())
        settings = json.loads(self.plan.read_bytes())
        commands = {"C#": ["dotnet", self.proc.parent / "Probe.dll"],
                    "Blood": [self.proc.parent / "soak"], "Rattle": [self.proc.parent / "soak"]}
        with patch.dict(proxied.run.SERVERS, commands), patch.object(proxied.admission, "origin_server") as launch:
            for name in commands:
                inputs = proxied.inputs(name, nginx)
                for change in (dict(origin_start_ns=1), dict(nginx="f" * 64), dict(template="e" * 64),
                               dict(app={k: "d" * 64 for k in inputs["app"]})):
                    plan = settings | inputs | dict(server=name, driver_start_ns=START) | change
                    self.plan.write_text(json.dumps(plan))
                    with self.subTest(server=name, field=list(change)), self.assertRaises(ValueError):
                        proxied.measure(name, nginx, 200, 60, self.traffic, start_ns=START, plan_path=self.plan)
            launch.assert_not_called()
            self.assertFalse(self.traffic.exists())

    def test_capture_and_join_with_simulated_host_and_traffic(self):
        # Exercise the two file writers, without sleeping or opening sockets.
        plan = json.loads(self.plan.read_text())
        plan["origin_start_ns"] = plan["driver_start_ns"]
        plan["collect_outcomes"] = True
        self.plan.write_text(json.dumps(plan))
        start = plan["origin_start_ns"]
        identity = self.summary["origin_identity"]
        pid = identity["pid"]
        log = self.proc.parent / "attempts.log"
        log.write_text(self.summary["attempt_log"])
        hashes = {key: plan[key] for key in ("app", "nginx", "template")}
        edge = nullcontext((9000, None, log))
        observed = self.summary["recovery"]

        @contextmanager
        def origin(*args, totals, **kwargs):
            self.assertEqual(totals, {})
            yield 8000, pid
            totals.update(dict.fromkeys((*OUTCOMES, "HandlerTimeout"), 0))
            totals["Completed"] = self.offers["checked"] + 3  # Two recovery requests and the final /free.

        async def dispatch(traffic, seconds, *, start_ns):
            traffic.completed = [lane["checked"] for lane in self.offers["lanes"]]
            traffic.served = sum(traffic.completed)
            traffic.record(self.offers)

        async def recover(traffic, seconds, pid, origin, row):
            row.update(observed)

        with (patch.object(proxied, "inputs", return_value=hashes),
              patch.object(proxied, "origin_identity", return_value=identity),
              patch.object(proxied.admission, "origin_server", origin),
              patch.object(proxied.trial, "edge", return_value=edge),
              patch.object(proxied.Traffic, "run", dispatch),
              patch.object(proxied.recovery, "baseline", AsyncMock(return_value=observed["baseline"])),
              patch.object(proxied.recovery, "observe", recover),
              patch.object(proxied.run, "ask", AsyncMock(return_value=b"33554432")),
              redirect_stdout(StringIO()) as output):
            self.assertEqual(proxied.measure("C#", None, 200, 60, self.traffic,
                                             start_ns=start, plan_path=self.plan), 0)
            self.assertEqual(json.loads(output.getvalue())["origin_pid"], pid)

        now = 0

        def sleep(seconds):
            nonlocal now
            now += round(seconds * resources.SECOND)

        with (patch.object(resources.time, "monotonic_ns", lambda: now),
              patch.object(resources.time, "sleep", sleep),
              patch.object(resources.limits, "inspect", side_effect=lambda pid: self.sample())):
            resources.capture(self.samples, pid, "C#", start, ERROR,
                              plan_sha256=sha256(self.plan.read_bytes()).hexdigest())
        result = trial.score(self.plan, self.traffic, self.samples)
        self.assertEqual(trial.status(result), 0)
        self.assertEqual(result["outcomes"]["Completed"], self.offers["checked"] + 3)
