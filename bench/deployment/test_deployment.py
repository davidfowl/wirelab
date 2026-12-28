"""Controls for the schedule, executable identities and measurement boundaries."""
from contextlib import redirect_stdout
from io import StringIO
from itertools import pairwise, permutations
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bench.scale.run import command
from .report import HERE, read, report
from . import run
from .run import BUILDS, SIZE, plan


class Deployment(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "trials.jsonl").read_text().splitlines()))

    def replay(self):
        return read(map(json.dumps, self.rows))[1]

    def test_order_and_predecessors(self):
        rounds = [[key for n, key in plan() if n == i] for i in range(1, 9)]
        self.assertEqual(len(list(plan())), 64)
        for group in [*rounds, *zip(*rounds, strict=True)]:
            self.assertCountEqual(group, BUILDS.keys())
        self.assertCountEqual([pair for group in rounds for pair in pairwise(group)],
                              permutations(BUILDS, 2))
        self.assertEqual(BUILDS["shared"], BUILDS["repeat"])

    def test_capacity(self):
        for name, (engine, _) in BUILDS.items():
            if name != "nginx":
                args = command(engine, ["app", "port"], None, SIZE)
                extra = ["8"] if name in ("blood", "rattle") else []
                self.assertEqual(args, ["app", "port", *extra, "1024"])

    def test_all_builds_measured(self):
        trials = self.replay()
        self.assertEqual(sum(t["checked"] for group in trials.values() for t in group), 1_280_000)
        with redirect_stdout(StringIO()):
            self.assertEqual(report(trials), 0)

    def test_no_missing_repeat_or_reordering(self):
        self.rows[1], self.rows[2] = self.rows[2], self.rows[1]
        with self.assertRaises(ValueError):
            self.replay()
        self.rows[1], self.rows[2] = self.rows[2], self.rows[1]
        self.rows.pop(-2)
        with self.assertRaises(ValueError):
            self.replay()

    def test_cannot_skip_blood_or_hide_failed_wave(self):
        index = next(i for i, t in enumerate(self.rows) if t.get("server") == "blood")
        self.rows[index] = dict(server="blood", round=1, clients=SIZE, status="worker limit")
        with self.assertRaises(ValueError):
            self.replay()
        self.rows[index]["status"] = "wave failed"
        with redirect_stdout(StringIO()):
            self.assertEqual(report(self.replay()), 1)

    def test_matching_builds(self):
        self.rows[-1]["active"] = "0" * 64
        with self.assertRaises(ValueError):
            self.replay()
        self.rows[-1] = self.rows[0]
        self.rows[0]["trim/Http11.dll"] = self.rows[0]["self/Http11.dll"]
        with self.assertRaises(ValueError):
            self.replay()

    def test_readings(self):
        for field, wrong in (("clients", 100), ("checked", 19999), ("after_kib", 0),
                             ("delay_ns", 999_999_999), ("ready_kib", -1)):
            with self.subTest(field=field):
                old = self.rows[1][field]
                self.rows[1][field] = wrong
                with self.assertRaises(ValueError):
                    self.replay()
                self.rows[1][field] = old

    def capture(self, profile=None):
        # Exercise the CLI, including both sets of fingerprints. Only the
        # server trial itself is replaced with checked measurements.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / "out"
            args = [tmp, str(output)]
            files = ["active", "native/Store"]
            if profile:
                args += ["--profile", profile]
                files.extend(path for path in self.rows[0] if path.startswith("jit/"))
            for file in files:
                path = root / file
                path.parent.mkdir(exist_ok=True)
                if file.endswith("runtimeconfig.json"):
                    path.write_text('{"runtimeOptions":{"configProperties":{"System.GC.Server":true}}}')
                else:
                    path.write_text(file)
            fixture = {k: v for k, v in self.rows[1].items() if k not in ("round", "server", "clients")}
            with patch.object(run, "trial", return_value=fixture), redirect_stdout(StringIO()):
                run.main(args)
            self.rows = list(map(json.loads, output.read_text().splitlines()))

    def test_default_runs_aot_only(self):
        self.capture()
        self.assertEqual(self.rows[0]["profile"], "aot")
        self.assertEqual(set(self.rows[0]["builds"]), {"active", "native/Store"})
        trials = self.replay()
        self.assertEqual(list(trials), ["aot"])
        self.assertEqual(len(trials["aot"]), 8)
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(report(trials), 0)
        self.assertNotIn("Paired ratios", out.getvalue())
        self.rows[0] = self.rows[-1] = self.rows[0]["builds"]
        with self.assertRaises(ValueError):
            self.replay()  # No partial archive qualifies as the original full run.

    def test_compare_balances_and_requires_both(self):
        self.capture("compare")
        self.assertEqual([r["server"] for r in self.rows[1:-1]], ["aot", "shared", "shared", "aot"] * 4)
        with redirect_stdout(StringIO()) as out:
            self.assertEqual(report(self.replay()), 0)
        self.assertIn("aot/shared", out.getvalue())
        self.rows.pop(-2)
        with self.assertRaises(ValueError):
            self.replay()

    def test_reject_changed_profile_or_missing_jit(self):
        self.capture("compare")
        self.rows[-1]["profile"] = "aot"
        with self.assertRaises(ValueError):
            self.replay()
        self.rows[-1] = self.rows[0]
        del self.rows[0]["builds"]["jit/Http11.dll"]
        with self.assertRaises(ValueError):
            self.replay()

    def test_jit_publish_cannot_stand_in_for_aot(self):
        with TemporaryDirectory() as tmp:
            native = Path(tmp) / "native"
            native.mkdir()
            (native / "Store.dll").touch()
            with self.assertRaisesRegex(ValueError, "Native AOT"):
                run.fingerprints(Path(tmp), ("aot",))

    def test_full_profile_keeps_historical_schedule(self):
        trials = self.replay()
        self.rows[0] = self.rows[-1] = dict(profile="full", builds=self.rows[0])
        self.assertEqual(self.replay(), trials)
