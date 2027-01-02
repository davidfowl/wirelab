"""Test the proposed budgets on a simulated origin clock without sending work."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from . import admission, resources as r, trial
from .test_limits import PID, SyntheticOrigin

START = 2 * r.SECOND
ERROR = 1_000_000
LISTENER = dict(port=8000, fd=5, inode=71)


class Resources(SyntheticOrigin):
    def setUp(self):
        super().setUp()
        self.base = self.sample()
        self.rows = [dict(self.base, began_ns=0, ended_ns=1)]
        for i, (early, late) in enumerate(r.schedule(START, ERROR)):
            for instant in (early - 1, late):
                row = deepcopy(self.base)
                row.update(began_ns=instant, ended_ns=instant + 1)
                row["cpu"]["usage_usec"] += i * r.CPU_US
                self.rows.append(row)

    def score(self, name="C#"):
        return r.score(self.rows, name, START, ERROR)

    def observe_csharp(self, *, local=True, sampled_rss=False):
        path = Path(self.enterContext(TemporaryDirectory())) / "samples.jsonl"
        identity = {k: self.base["identity"][k] for k in ("pid", "start_ticks", "group_inode")}
        plan = dict(server="C#", driver_start_ns=START, origin_start_ns=START, uncertainty_ns=ERROR)
        if local:
            plan["local_resources"] = True
        if sampled_rss:
            plan.update(rss_policy=trial.RC12_RSS, candidate=dict(revision=trial.RC12))
        pipe = MagicMock()
        readings = iter(deepcopy(self.rows))
        now = 1

        def sleep(seconds):
            nonlocal now
            now += round(seconds * r.SECOND)

        def inspect(pid, *, rss_rollup=False):
            self.assertEqual(pid, PID)
            self.assertIs(rss_rollup, local)
            row = next(readings)
            if rss_rollup:
                row["rollup"] = dict(rss_kib=12345, began_ns=now, ended_ns=now)
            return row

        with (patch.object(r.time, "monotonic_ns", lambda: now), patch.object(r.time, "sleep", sleep),
              patch.object(r.limits, "inspect", inspect)):
            r.observe(path, identity, plan, "d" * 64, pipe)
        rows = [json.loads(line) for line in path.read_text().splitlines()[1:]]
        return path, rows, [call.args[0] for call in pipe.send.call_args_list]

    def test_local_hwm_diagnostic_preserves_raw_readings_and_strict_verdict(self):
        for drop in (0, 16):
            with self.subTest(drop=drop), patch.dict(self.rows[10], hwm_kib=self.base["hwm_kib"] - drop):
                path, rows, messages = self.observe_csharp()
                self.assertEqual(len(rows), 43)
                self.assertEqual([row["hwm_kib"] for row in rows], [row["hwm_kib"] for row in self.rows])
                for row in rows:
                    self.assertEqual(row["rollup"], dict(rss_kib=12345, began_ns=row["began_ns"],
                                                         ended_ns=row["ended_ns"]))
                opening, outcome = messages
                self.assertIn("origin", opening)
                if drop:
                    self.assertIn("incomplete", outcome)
                    with self.assertRaisesRegex(ValueError, "lifetime counter decreased"):
                        r.replay(path, "C#", START, ERROR, plan_sha256="d" * 64)
                else:
                    report = r.replay(path, "C#", START, ERROR, plan_sha256="d" * 64)
                    self.assertEqual((opening, outcome), (report["opening"], {"complete": True}))

    def test_rc12_reports_each_drop_without_replacing_raw_samples(self):
        # A fall before admission, RC12's reading 11 and the last boundary.
        peak = self.base["hwm_kib"]
        for index, drop in ((1, 4), (10, 16), (-1, 8)):
            self.rows[index]["hwm_kib"] -= drop
        path, rows, messages = self.observe_csharp(sampled_rss=True)
        self.assertEqual(len(rows), 43)
        self.assertEqual([row["hwm_kib"] for row in rows], [row["hwm_kib"] for row in self.rows])
        report = r.replay(path, "C#", START, ERROR, plan_sha256="d" * 64, sampled_rss=True)
        self.assertEqual(messages, [report["opening"], {"complete": True}])
        self.assertEqual(report["hwm_drops_kib"], [4, 16, 8])
        self.assertEqual(report["hwm_kib"], peak - 8)
        self.assertEqual(report["max_hwm_kib"], peak)
        self.assertEqual(report["misses"], [])

    def test_rc12_earlier_reported_peak_still_counts_after_a_drop(self):
        for excess in (0, 1):
            peak = (176 << 10) + excess
            with self.subTest(excess=excess), patch.dict(self.rows[9], hwm_kib=peak):
                path, _, _ = self.observe_csharp(sampled_rss=True)
                report = r.replay(path, "C#", START, ERROR, plan_sha256="d" * 64, sampled_rss=True)
                self.assertEqual(report["max_hwm_kib"], peak)
                self.assertEqual(report["misses"], ["process RSS high water"] if excess else [])

    def test_hwm_diagnostic_never_extends_admission_or_nonlocal_capture(self):
        for local, index in ((True, 1), (False, 10)):
            with self.subTest(local=local), patch.dict(self.rows[index], hwm_kib=self.base["hwm_kib"] - 16):
                _, rows, messages = self.observe_csharp(local=local)
                self.assertEqual(len(rows), index + 1)
                self.assertEqual(len(messages), 1 if local else 2)
                self.assertIn("incomplete", messages[-1])
                self.assertTrue(all(("rollup" in row) == local for row in rows))

    def test_local_diagnostics_stop_on_other_failures(self):
        # Another fault can coincide with the fall or follow it.
        for index in (10, 11):
            row = self.rows[index]
            for target, change, verdict in ((row["events"], dict(high=1), "rejected"),
                                            (row["identity"], dict(start_ticks=12346), "incomplete"),
                                            (row, dict(peak_bytes=row["peak_bytes"] - 1), "incomplete"),
                                            (row["cpu"], dict(usage_usec=1), "incomplete")):
                for sampled in (False, True):
                    with (self.subTest(index=index, change=change, sampled=sampled), patch.dict(target, change),
                          patch.dict(self.rows[10], hwm_kib=self.base["hwm_kib"] - 16)):
                        _, rows, messages = self.observe_csharp(sampled_rss=sampled)
                        self.assertEqual(len(rows), index + 1)
                        self.assertIn(verdict, messages[-1])

    def test_placement_preserves_the_origin_command(self):
        command = ["dotnet", "Probe.dll", "8000", "64", "33554432"]
        with self.assertRaises(ValueError):
            admission.group_command(self.group, command, self.mount)
        (self.group / "cgroup.procs").write_text("")
        args, inode = admission.group_command(self.group, command, self.mount)
        self.assertEqual(args, ["cgexec", "-g", "cpu,memory,cpuset:/origin", *command])
        self.assertEqual(inode, self.group.stat().st_ino)
        for path in (self.mount, self.proc):
            with self.assertRaises(ValueError):
                admission.group_command(path, command, self.mount)

    def test_only_validated_before_sample_can_release_driver(self):
        identity = self.score()["origin_identity"]
        plan = dict(server="Blood", driver_start_ns=START, origin_start_ns=START, uncertainty_ns=ERROR)
        for mode in ("valid", "shared", "late", "changed"):
            path = self.proc.parent / mode
            pipe = MagicMock()
            first, second = deepcopy(self.base), deepcopy(self.base)
            if mode == "shared":
                second["processes"] = 2
            if mode == "changed":
                second["identity"]["start_ticks"] += 1
            now = 0

            def sleep(seconds):
                nonlocal now
                now += round(seconds * r.SECOND) + (r.LEAD + 1 if mode == "late" else 0)

            with (patch.object(r.time, "monotonic_ns", lambda: now), patch.object(r.time, "sleep", sleep),
                  patch.object(r.limits, "inspect", side_effect=[first] + [deepcopy(second) for _ in self.rows[1:]])):
                r.observe(path, identity, plan, "d" * 64, pipe)
            messages = [call.args[0] for call in pipe.send.call_args_list]
            if mode == "valid":
                report = r.replay(path, "Blood", START, ERROR, plan_sha256="d" * 64)
                self.assertEqual(messages, [report["opening"], {"complete": True}])
                r.check_opening(messages[0], identity, START - 1, START)
                for when in (messages[0]["ended_ns"] - 1, START, START + 1):
                    with self.assertRaises(ValueError):
                        r.check_opening(messages[0], identity, when, START)
                with self.assertRaises(ValueError):
                    r.check_opening(messages[0], dict(identity, pid=1), START - 1, START)
            else:
                self.assertEqual(len(path.read_text().splitlines()), 3)
                self.assertEqual(len(messages), 1)
                self.assertIn("rejected" if mode == "shared" else "incomplete", messages[0])

    def test_driver_waits_for_both_observer_messages(self):
        identity = self.score()["origin_identity"]
        plan = dict(driver_start_ns=START, uncertainty_ns=0)
        sample = dict(origin=identity, ended_ns=START - 2, sha256="d" * 64)
        for mode in ("valid", "timeout", "rejected", "unfinished", "incomplete"):
            with self.subTest(mode=mode), patch.object(r.multiprocessing, "get_context") as spawn, \
                    patch.object(r.time, "monotonic_ns", return_value=START - 1):
                reader, writer = MagicMock(), MagicMock()
                spawn.return_value.Pipe.return_value = reader, writer
                child = spawn.return_value.Process.return_value
                child.exitcode = None if mode == "unfinished" else 0
                child.is_alive.return_value = mode in ("timeout", "unfinished")
                reader.poll.return_value = mode != "timeout"
                first = dict(rejected="shared") if mode == "rejected" else sample
                reader.recv.side_effect = [first, dict(complete=mode != "incomplete")]
                started = False
                try:
                    with r.observing(self.proc / "output", identity, plan, "a" * 64) as receipt:
                        self.assertEqual(receipt, dict(sample=sample, accepted_ns=START - 1))
                        child.join.assert_not_called()
                        started = True
                except ValueError as error:
                    self.assertNotEqual(mode, "valid")
                    self.assertEqual(isinstance(error, r.WrongHost), mode == "rejected")
                else:
                    self.assertEqual(mode, "valid")
                self.assertEqual(started, mode in ("valid", "unfinished", "incomplete"))
                reader.poll.assert_called_once_with(1 / r.SECOND)
                self.assertEqual(child.terminate.called, mode in ("timeout", "unfinished"))
                child.close.assert_called_once()

    def test_exact_limits(self):
        self.rows[-1].update(peak_bytes=r.PEAK_BYTES, hwm_kib=176 << 10)
        result = self.score()
        self.assertEqual(len(result["windows"]), 20)
        self.assertEqual((result["misses"], result["uncertain_windows"]), ([], []))

    def test_missing_or_changed_listener_inside_a_window(self):
        for row in self.rows:
            row["listener"] = LISTENER
        self.assertEqual(self.score()["listener"], LISTENER)
        for changed in (dict(inode=72), dict(fd=6), dict(port=8001), dict(inode=71.0)):
            with patch.dict(self.rows[20], listener=LISTENER | changed), self.assertRaisesRegex(ValueError, "listener"):
                self.score()
        del self.rows[20]["listener"]
        with self.assertRaisesRegex(ValueError, "listener"):
            self.score()

    def test_average_hides_one_overrun_and_an_uncertain_window(self):
        # Boundary 1 is one microsecond later on both counters.
        # Boundary 3 straddles the limit for both adjacent windows.
        for i, delta in ((3, 1), (4, 1), (7, -1), (8, 1)):
            self.rows[i]["cpu"]["usage_usec"] += delta
        result = self.score()
        self.assertEqual(result["misses"], ["window 1 over CPU budget"])
        self.assertEqual(result["uncertain_windows"], [3, 4])
        third = result["windows"][2]
        self.assertEqual((third["lower_usage_usec"], third["upper"]["usage_usec"]), (89_999_999, 90_000_001))

    def test_group_and_process_peaks_survive_recovery(self):
        for row in self.rows[5:]:
            row.update(peak_bytes=r.PEAK_BYTES + 1, hwm_kib=(80 << 10) + 1)
        for name in ("Blood", "Rattle"):
            self.assertEqual(self.score(name)["misses"], ["group memory peak", "process RSS high water"])
        self.assertEqual(self.score()["misses"], ["group memory peak"])

    def test_missing_or_straddling_read(self):
        for index, key, delta in ((1, "ended_ns", 1), (2, "began_ns", -1)):
            self.rows[index][key] += delta
            with self.assertRaisesRegex(ValueError, "unbracketed"):
                self.score()
            self.rows[index][key] -= delta
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.score()

    def test_reject_stale_issues_identity_or_decreasing_counters(self):
        for key, field in (("limits", "memory_bytes"), ("events", "high"), ("identity", "pid"),
                           ("identity", "group_inode"), ("identity", "start_ticks"),
                           ("cpu", "usage_usec"), ("cpu", "nr_throttled"), ("cpu", "throttled_usec")):
            row = self.rows[3][key]
            with self.subTest(field=field), patch.dict(row, {field: row[field] + 1}), self.assertRaises(ValueError):
                self.score()
        for key in ("hwm_kib", "peak_bytes"):
            with patch.dict(self.rows[3], {key: self.rows[3][key] + 1}), self.assertRaises(ValueError):
                self.score()

    def test_capture_replay_and_wrong_host(self):
        path = Path(self.enterContext(TemporaryDirectory())) / "trial.jsonl"
        now = 0

        def sleep(seconds):
            nonlocal now
            now += round(seconds * r.SECOND)

        with patch.object(r.time, "monotonic_ns", lambda: now), patch.object(r.time, "sleep", sleep), \
                patch.object(r.limits, "inspect", side_effect=lambda pid: deepcopy(self.base)):
            r.capture(path, PID, "Blood", START, ERROR)
            self.assertEqual(r.replay(path, "Blood", START, ERROR)["misses"], [])
            with self.assertRaises(ValueError):
                r.replay(path, "Blood", START + 1, ERROR)
            with self.assertRaises(FileExistsError):
                r.capture(path, PID, "Blood", START, ERROR)
            self.base["processes"] = 2
            with self.assertRaises(r.WrongHost):
                r.capture(path.with_suffix(".bad"), PID, "Blood", START, ERROR)
            self.assertEqual(len(path.with_suffix(".bad").read_text().splitlines()), 2)
