import argparse
from contextlib import redirect_stderr
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import matrix
from .active import report as active
from .active.run import CONTROL, WITH_HYPER, parse_servers, plan
from .active.test_active import trial as active_trial
from .idle import report as idle
from .idle.test_report import trial as idle_trial
from .requests import report as requests
from .requests.test_report import trial as request_trial
from .run import listener


class MatrixTests(unittest.TestCase):
    @patch.object(matrix.subprocess, "run")
    def test_capture_and_replay_the_same_series(self, run):
        run.return_value.returncode = 0
        with TemporaryDirectory() as tmp:
            folder = Path(tmp) / "fresh"
            matrix.capture(folder, "go-origin", "nginx", "hyper-store")
            captured = [Path(call.kwargs["stdout"].name) for call in run.call_args_list]
            self.assertEqual(len(set(captured)), 6)
            for call, path in zip(run.call_args_list, captured, strict=True):
                self.assertEqual("hyper-store" in call.args[0], path.name != "settle.jsonl")
            with self.assertRaises(FileExistsError):
                matrix.capture(folder, "go-origin", "nginx", "hyper-store")
            run.reset_mock()
            matrix.replay(folder)
            files = [arg for call in run.call_args_list for arg in call.args[0] if isinstance(arg, Path)]
            self.assertCountEqual(files, captured)
            for call in run.call_args_list:
                self.assertEqual("--with-hyper" in call.args[0], "--read" not in call.args[0])
            run.reset_mock()
            matrix.replay(folder, legacy=True)
            self.assertTrue(all("--with-hyper" not in c.args[0] for c in run.call_args_list))

    @patch.object(matrix.subprocess, "run")
    def test_reports_continue_after_failure(self, run):
        run.return_value.returncode = 1
        with self.assertRaisesRegex(SystemExit, "active.report.*requests.report"):
            matrix.replay(Path("missing"))
        self.assertEqual(run.call_count, 4)

    def test_hyper_needs_a_binary(self):
        with patch("sys.argv", ["run", "--server", "Hyper"]), redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                parse_servers(argparse.ArgumentParser())
        with patch("sys.argv", ["run", "--hyper", __file__]):
            self.assertEqual(parse_servers(argparse.ArgumentParser()).server, WITH_HYPER)

    def test_extended_schedules(self):
        def check_profile(make, read):
            sample = make()
            case = sample.get("case", 100)
            rows = []
            for _, _, name in plan(1, WITH_HYPER, [case]):
                row = dict(sample, server=name)
                if "clients" in row:
                    row.update(listener(name, row["clients"]))
                rows.append(row)
            self.assertEqual(len(read(map(json.dumps, rows))), 10)
            for name in ("Hyper", CONTROL):
                with self.subTest(missing=name), self.assertRaises(ValueError):
                    read(json.dumps(r) for r in rows if r["server"] != name)
            hyper = next(r for r in rows if r["server"] == "Hyper")
            with self.assertRaises(ValueError):
                read(map(json.dumps, rows + [hyper]))
            hyper["cpu_ns"] = -1
            with self.assertRaises(ValueError):
                read(map(json.dumps, rows))

        check_profile(active_trial, lambda lines: active.read(lines, 1, WITH_HYPER, [100]))
        check_profile(lambda: idle_trial(100), lambda lines: idle.read(lines, 1, [100], WITH_HYPER))
        check_profile(lambda: request_trial("churn"),
                      lambda lines: requests.read(lines, 1, ["churn"], WITH_HYPER))

    def test_new_runs_require_the_blood_worker_pool(self):
        for make, read in (
            (active_trial, lambda lines: active.read(lines, 1, WITH_HYPER, [100])),
            (lambda: idle_trial(100), lambda lines: idle.read(lines, 1, [100], WITH_HYPER)),
        ):
            rows = [dict(make(), server=name) for _, _, name in plan(1, WITH_HYPER, [100])]
            with self.assertRaisesRegex(ValueError, "Blood worker pool"):
                read(map(json.dumps, rows))
