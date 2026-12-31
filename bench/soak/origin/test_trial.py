"""Join two synthetic clock windows without starting the driver or an origin."""
from contextlib import contextmanager, nullcontext, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from unittest.mock import AsyncMock, patch

from tests.library.outcomes import OUTCOMES

from . import clock, demand, proxied, replay, resources, trial
from .test_continuous import MS, summary, uninterrupted
from .test_limits import SyntheticOrigin
from .test_resources import ERROR, LISTENER, START


class Trial(SyntheticOrigin):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(demand, "PERIODS", 2))
        self.plan = self.proc.parent / "plan.json"
        self.traffic = self.proc.parent / "traffic.jsonl"
        self.samples = self.proc.parent / "samples.jsonl"
        start = 10 * resources.SECOND
        sent = start - resources.SECOND
        self.exchange = dict(send_ns=sent - MS // 2, receive_ns=sent + MS // 2,
                             stamp_ns=START - resources.SECOND, drift_ppb=500, error_ns=100)
        app = {"Probe.dll": "c" * 64, "Http11.dll": "d" * 64}
        self.plan.write_text(json.dumps(dict(server="C#", rate=200, driver_start_ns=start,
                                             origin_start_ns=START, uncertainty_ns=ERROR, clock_exchange=self.exchange,
                                             nginx="a" * 64, template="b" * 64, app=app)))
        digest = sha256(self.plan.read_bytes()).hexdigest()
        self.header = dict(server="C#", start_ns=START, uncertainty_ns=ERROR, plan_sha256=digest)
        base = dict(self.sample(), listener=LISTENER)
        idle = START - 100 * MS
        self.rows = [dict(base, began_ns=idle, ended_ns=idle + 1)]
        for i, (early, late) in enumerate(resources.schedule(START, ERROR)):
            for instant in (early - 1, late):
                cpu = base["cpu"].copy()
                cpu["usage_usec"] += i * resources.CPU_US
                self.rows.append(dict(base, cpu=cpu, began_ns=instant, ended_ns=instant + 1))
        identity = {k: base["identity"][k] for k in ("pid", "start_ticks", "group_inode")}
        self.offers = dict(uninterrupted(), start_ns=start, ready_ns=start + MS)
        self.batch = dict(server="C#", plan_sha256=digest, origin_identity=identity, offers=self.offers)
        self.summary = dict(summary(self.offers), plan_sha256=digest, app=app, origin_identity=identity)
        for key in ("baseline", "first", "last"):
            self.summary["recovery"][key] = dict(self.summary["recovery"][key], listener=LISTENER)

    def score(self, candidate_inputs=None):
        self.traffic.write_text(json.dumps(self.batch) + "\n" + json.dumps(self.summary) + "\n")
        self.samples.write_text("".join(json.dumps(row) + "\n" for row in [self.header, *self.rows]))
        return trial.score(self.plan, self.traffic, self.samples, candidate_inputs=candidate_inputs)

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

    def split_candidate(self, **options):
        from .split import receipt

        plan = json.loads(self.plan.read_bytes())
        expected = {k: plan[k] for k in ("server", "app", "nginx", "template")}
        expected["candidate"] = dict(route_args=["64"], outcome_args=["64", "--outcomes"])
        plan.update(expected, split_driver=True, collect_outcomes=True, counter_sha256="e" * 64, **options)
        self.plan.write_text(json.dumps(plan))
        digest = sha256(self.plan.read_bytes()).hexdigest()
        for record in (self.header, self.batch, self.summary):
            record["plan_sha256"] = digest
        totals = dict.fromkeys((*OUTCOMES, "HandlerTimeout"), 0)
        totals["Completed"] = self.summary["checked"] + self.summary["burst_checked"] + 3
        self.rows[1].update(began_ns=START - 3 * MS, ended_ns=START - 2 * MS)
        start = receipt.recovery_start(plan)
        self.assertEqual(start, START - ERROR - 2500)
        tail = self.summary["recovery"]["tail_ns"]
        opening = dict(sample=resources.opening(self.header, *self.rows[:2]),
                       accepted_ns=START - 2 * MS, driver_accepted_ns=plan["driver_start_ns"] - MS,
                       driver_tail_ns=tail - MS, origin_tail_ns=start + tail, recovery_start_ns=start)
        # Record a sample every 500 ms through the 60 s synthetic run.
        identity = self.summary["origin_identity"]
        base = dict(listener=LISTENER, queued=0, sockets=1, syn_recv=0, fds=51, threads=17,
                    ListenDrops=0, ListenOverflows=0, soft=512, hard=512, somaxconn=4096,
                    tcp_max_syn_backlog=2048, backlog=1024, ss_queued=0)
        samples = [dict(base, began_ns=start + i * MS, ended_ns=start + i * MS)
                   for i in range(-500, 65_001, 500)]

        def counter(instant, value):
            return dict(began_ns=instant, ended_ns=instant, pid=identity["pid"], allocated=value)

        def nginx(instant, step):
            processes = [dict(pid=5000 + i, start_ticks=100 + i, group_inode=identity["group_inode"] + 1,
                              user_ticks=10 + i * step, system_ticks=5 + step,
                              rss_kib=1000 * i + 100 * step, hwm_kib=4000) for i in (1, 2, 3)]
            return dict(began_ns=instant, ended_ns=instant + 1, hz=100, processes=processes)

        self.summary["proxy_cost"] = dict(before=nginx(START - ERROR - 2, 0),
                                          after=nginx(start + self.summary["recovery"]["observed_ns"], 1))
        record = dict(samples=samples, identity=identity, counter_sha256=plan["counter_sha256"],
                      before=counter(1, 0), after=counter(start + 65_000 * MS, 300_000_000))
        self.summary.update(opening=opening, outcomes=totals, candidate=expected["candidate"], application=record)
        return expected, plan

    def test_split_proxy_cost_includes_master_and_both_workers(self):
        expected, _ = self.split_candidate()
        result = self.score(expected)["proxy_cost"]
        for key, value in dict(cpu_ticks=9, hz=100, rss_before_kib=6000, rss_after_kib=6300).items():
            self.assertEqual(result[key], value, key)

    def test_split_proxy_cost_requires_stable_workers_through_recovery(self):
        expected, _ = self.split_candidate()
        cost = self.summary["proxy_cost"]
        before, after = cost["before"], cost["after"]
        processes = after["processes"]
        with self.subTest(missing=True), patch.dict(self.summary), self.assertRaises(ValueError):
            del self.summary["proxy_cost"]
            self.score(expected)
        for target, change in ((before, dict(ended_ns=START - ERROR)),
                               (after, dict(began_ns=after["began_ns"] - 1)),
                               (after, dict(hz=250)),
                               (after, dict(processes=processes[:2])),
                               (after, dict(processes=[*processes[:2], processes[1]])),
                               (processes[2], dict(pid=7000)),
                               (processes[2], dict(start_ticks=104)),
                               (processes[2], dict(user_ticks=9)),
                               (processes[2], dict(system_ticks=4))):
            with self.subTest(change=change), patch.dict(target, change), self.assertRaises(ValueError):
                self.score(expected)
        for snapshot in before, after:
            for process in snapshot["processes"]:
                process["group_inode"] = self.summary["origin_identity"]["group_inode"]
        with self.assertRaises(ValueError):
            self.score(expected)

    def test_split_proxy_cost_must_cover_expired_recovery(self):
        expected, _ = self.split_candidate()
        observed = self.summary["recovery"]
        self.summary["recovery"] = dict(baseline=observed["baseline"], tail_ns=observed["tail_ns"],
                                        expired_ns=observed["observed_ns"])
        self.assertIn("recovery deadline expired", self.score(expected)["steady_offer_issues"])
        self.summary["proxy_cost"]["after"]["began_ns"] -= 1
        with self.assertRaises(ValueError):
            self.score(expected)

    def test_separate_candidate_requires_both_receipts_and_full_recovery_margin(self):
        expected, plan = self.split_candidate()
        record, opening = self.summary["application"], self.summary["opening"]
        start = opening["recovery_start_ns"]
        tail = self.summary["recovery"]["tail_ns"]
        self.assertEqual(trial.status(self.score(expected)), 0)
        with patch.dict(record["samples"][2], queued=57):
            result = self.score(expected)
            self.assertEqual(trial.status(result), 1)
            self.assertEqual(result["misses"], ["accept queue"])
        with patch.dict(record, counter_sha256="a" * 64), self.assertRaises(ValueError):
            self.score(expected)
        for change in (dict(driver_accepted_ns=plan["driver_start_ns"]), dict(accepted_ns=START - ERROR),
                       dict(driver_tail_ns=tail + 1), dict(driver_tail_ns=0),
                       dict(recovery_start_ns=start + 1, origin_tail_ns=start + tail + 1)):
            with self.subTest(change=change), patch.dict(opening, change), self.assertRaises(ValueError):
                self.score(expected)
        for change in (dict(split_driver=False), dict(control_archive="hash"), dict(collect_outcomes=False),
                       dict(clock_exchange=dict(self.exchange, drift_ppb=0)),
                       dict(clock_exchange=dict(self.exchange, error_ns=0))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                clock.check(plan | change)

    def test_stress_never_counts_as_a_service_pass(self):
        from .split.test_driver import stress_report

        offers, _ = stress_report(60)
        self.batch["offers"] = offers
        recovery = self.summary["recovery"]
        self.summary.update(summary(offers), recovery=recovery)
        expected, plan = self.split_candidate(rate=400, stress=True)
        self.summary["application"]["after"]["allocated"] = 600_000_000
        result = self.score(expected)
        self.assertEqual([row["traffic"]["scheduled"] for row in result["windows"]], [12_000, 12_000])
        self.assertIsNone(result["application"]["allocation"]["allowance_bytes"])
        self.assertEqual(trial.status(result), 3)
        self.rows[-1]["cpu"]["usage_usec"] += 1
        self.assertEqual(trial.status(self.score(expected)), 2)
        self.summary["errors"] = ["driver reported failed work"]
        self.assertEqual(trial.status(self.score(expected)), 1)
        for change in (dict(rate=200), dict(stress=False), dict(stress=1), dict(candidate=None)):
            self.plan.write_text(json.dumps(plan | change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                trial.read_plan(self.plan)
        del plan["stress"]
        self.plan.write_text(json.dumps(plan))
        with self.assertRaises(ValueError):
            trial.read_plan(self.plan)

    def test_exchange_covers_setup_and_all_twenty_windows(self):
        plan = json.loads(self.plan.read_bytes())
        start = plan["driver_start_ns"]
        # A 5 ns round trip ending 1 s before start. At 1 ppb, the
        # earliest possible stamp needs an extra ns of outward rounding.
        end = start - resources.SECOND
        sample = dict(send_ns=end - 5, receive_ns=end, stamp_ns=resources.SECOND,
                      drift_ppb=1, error_ns=2)
        with patch.object(demand, "PERIODS", 20):
            offset = START - start
            self.assertEqual(clock.bounds(sample, start), (offset - 603, offset + 609))
            for shift, required in ((0, 609), (3, 606), (8, 611)):
                plan.update(origin_start_ns=START + shift, clock_exchange=sample, uncertainty_ns=required)
                self.plan.write_text(json.dumps(plan))
                trial.read_plan(self.plan)
                plan["uncertainty_ns"] -= 1
                self.plan.write_text(json.dumps(plan))
                with self.assertRaisesRegex(ValueError, "too small"):
                    trial.read_plan(self.plan)

    def test_plan_and_idle_sample_must_follow_the_exchange(self):
        plan = json.loads(self.plan.read_bytes())
        start = plan["driver_start_ns"]
        for change in (dict(send_ns=start), dict(receive_ns=start), dict(stamp_ns=START - ERROR),
                       dict(drift_ppb=True), dict(drift_ppb=10**9), dict(error_ns=-1), dict(extra=0)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                clock.check(plan | dict(clock_exchange=self.exchange | change))
        with self.assertRaisesRegex(ValueError, "local clock"):
            clock.check(plan | dict(candidate={}))
        with self.assertRaisesRegex(ValueError, "require a pre-start"):
            clock.check({k: v for k, v in plan.items() if k != "clock_exchange"})
        self.rows[0]["began_ns"] = self.exchange["stamp_ns"]
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.score()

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

    def test_log_and_traffic_agree_on_a_different_listener(self):
        self.summary["origin_port"] = 8001
        self.summary["attempt_log"] = self.summary["attempt_log"].replace(":8000 ", ":8001 ")
        with self.assertRaisesRegex(ValueError, "nginx upstream"):
            self.score()
        for key in ("baseline", "first", "last"):
            self.summary["recovery"][key]["listener"] = dict(LISTENER, port=8001)
        with self.assertRaisesRegex(ValueError, "upstream listener in CPU"):
            self.score()

    def test_recovery_cannot_substitute_a_new_listener(self):
        with patch.dict(self.summary["recovery"]), self.assertRaisesRegex(ValueError, "listener"):
            del self.summary["recovery"]["first"]
            self.score()
        last = self.summary["recovery"]["last"]
        with patch.dict(last, listener=dict(LISTENER, inode=73)), self.assertRaisesRegex(ValueError, "listener"):
            self.score()
        for row in self.rows:
            del row["listener"]
        with self.assertRaisesRegex(ValueError, "missing or different upstream"):
            self.score()

    def test_expired_recovery_without_a_final_snapshot_is_a_miss(self):
        recovery = self.summary["recovery"]
        self.summary["recovery"] = dict(baseline=recovery["baseline"], tail_ns=recovery["tail_ns"],
                                        expired_ns=recovery["observed_ns"])
        result = self.score()
        self.assertEqual(trial.status(result), 1)
        self.assertIn("recovery deadline expired", result["steady_offer_issues"])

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
        settings.pop("clock_exchange")
        commands = {"C#": ["dotnet", self.proc.parent / "Probe.dll"],
                    "Blood": [self.proc.parent / "soak"], "Rattle": [self.proc.parent / "soak"]}
        with patch.dict(proxied.run.SERVERS, commands), patch.object(proxied.admission, "origin_server") as launch:
            for name in commands:
                inputs = proxied.inputs(name, nginx)
                same_start = dict(self.exchange, send_ns=resources.SECOND, receive_ns=resources.SECOND)
                for change in (dict(clock_exchange=same_start), dict(origin_start_ns=1),
                               dict(nginx="f" * 64), dict(template="e" * 64),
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
        del plan["clock_exchange"]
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
              patch.object(resources.sockets, "snapshot", return_value=dict(listener=LISTENER)) as scan,
              patch.object(resources.sockets, "recheck") as pinned,
              patch.object(resources.limits, "inspect", side_effect=lambda pid: self.sample())):
            resources.capture(self.samples, pid, "C#", start, ERROR, port=8000,
                              plan_sha256=sha256(self.plan.read_bytes()).hexdigest())
            scan.assert_called_once_with(pid, 8000)
            self.assertEqual(pinned.call_count, 2 * len(self.rows))
        result = trial.score(self.plan, self.traffic, self.samples)
        self.assertEqual(result["listener"], LISTENER)
        self.assertEqual(trial.status(result), 0)
        self.assertEqual(result["outcomes"]["Completed"], self.offers["checked"] + 3)
