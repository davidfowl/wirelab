"""Final accounting for an explicitly drained, dedicated log."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Timer
import unittest
from unittest.mock import patch

from .observe import account, scan
from .reconcile import reconcile
from .test_observe import FALLBACK
from .test_watch import CANDIDATE, LOCAL


class Recount(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.log = self.directory / "attempts.log"
        self.flag = self.directory / "enabled"
        self.observation = self.record(LOCAL + CANDIDATE)

    def record(self, rows):
        self.log.write_text(rows)
        counts = dict(local=0, candidate=0, fallback=0)
        self.assertIsNone(account(self.log, self.log.stat(), counts))
        return dict(outcome="sampled", stop="deadline", checks=2, peak_ns=1, **counts)

    def append(self, text):
        with self.log.open("a") as stream:
            stream.write(text)

    def test_after_stop(self):
        # The selector can still pick a local reply after the flag is gone.
        self.append(LOCAL.replace("local 0", "local 1") + CANDIDATE)
        result = reconcile(self.directory, self.observation)
        self.assertEqual(result["outcome"], "sampled")
        self.assertEqual(result["late"], dict(local=1, candidate=1, fallback=0))
        self.assertEqual(result["total"], dict(local=2, candidate=2, fallback=0))
        self.assertEqual(result, reconcile(self.directory, self.observation))

    def test_selected_local_in_initial_snapshot_remains_invalid(self):
        self.log.write_text(LOCAL.replace("local 0", "local 1"))
        counts = dict(local=0, candidate=0, fallback=0)
        self.assertEqual(account(self.log, self.log.stat(), counts), "invalid")
        self.assertNotIn("snapshot", counts)

    def test_size_taken_inside_a_record(self):
        for tail, expected in ((CANDIDATE, 2), (CANDIDATE + LOCAL, 2), ("", None)):
            self.log.write_text(LOCAL + CANDIDATE + CANDIDATE[:7] * bool(tail) + "local 0" * (not tail))
            rest = Timer(.02, self.append, (tail[7:],))
            rest.start()
            counts = dict(local=0, candidate=0, fallback=0)
            result = account(self.log, self.log.stat(), counts)
            rest.join()
            self.assertEqual(result, None if expected else "invalid")
            if expected:
                self.assertEqual((counts["local"], counts["candidate"]), (1, expected))
                self.assertEqual(counts["snapshot"]["bytes"], len(LOCAL + CANDIDATE * 2))

    def test_no_promotion(self):
        for initial, stop in (("inconclusive", "deadline"), ("inconclusive", "manual"),
                              ("failed", "wrong-response")):
            first = dict(self.record(LOCAL), outcome=initial, stop=stop)
            self.append(CANDIDATE)
            self.assertEqual(reconcile(self.directory, first)["outcome"], initial)

    def test_late_fallback(self):
        self.append(CANDIDATE + FALLBACK)
        result = reconcile(self.directory, self.observation)
        self.assertEqual((result["original"], result["outcome"]), ("sampled", "failed"))
        self.assertEqual(result["total"], dict(local=1, candidate=2, fallback=1))

    def test_replaced_even_with_identical_content(self):
        moved = self.log.rename(self.directory / "old")
        self.log.write_bytes(moved.read_bytes())
        with self.assertRaisesRegex(ValueError, "replaced"):
            reconcile(self.directory, self.observation)

    def test_changed_prefix(self):
        for text in (LOCAL, LOCAL + CANDIDATE.replace(".002", ".003"), CANDIDATE + LOCAL):
            self.log.write_text(text)
            with self.assertRaises(ValueError):
                reconcile(self.directory, self.observation)

    def test_unfinished_or_invalid_record(self):
        for tail in (LOCAL.rstrip(), LOCAL.replace("200", "204"), " " * 300 + LOCAL):
            self.log.write_text(LOCAL + CANDIDATE + tail)
            with self.assertRaises(ValueError):
                reconcile(self.directory, self.observation)

    def test_inconsistent_observation(self):
        for change in (dict(local=2), dict(checks=1), dict(stop="manual")):
            with self.assertRaises(ValueError):
                reconcile(self.directory, dict(self.observation, **change))

    def test_flag_present(self):
        self.flag.write_text("later")
        with self.assertRaisesRegex(ValueError, "enabled"):
            reconcile(self.directory, self.observation)
        self.assertEqual(self.flag.read_text(), "later")

    def test_drain_race(self):
        def append_during_recount(*args, **kwargs):
            self.append(LOCAL)
            return scan(*args, **kwargs)

        with patch(__package__ + ".reconcile.scan", side_effect=append_during_recount):
            with self.assertRaisesRegex(ValueError, "during recount"):
                reconcile(self.directory, self.observation)

    def test_missing_whole_record(self):
        with self.assertRaisesRegex(ValueError, "expected replies"):
            reconcile(self.directory, self.observation, expected=3)
        self.append(LOCAL)
        self.assertEqual(reconcile(self.directory, self.observation, expected=3)["outcome"], "sampled")

    def test_cli(self):
        file = self.directory / "sample.json"
        file.write_text(json.dumps(self.observation))
        args = [sys.executable, "-B", "-m", __package__ + ".reconcile", self.directory, file]
        self.assertEqual(subprocess.run(args, capture_output=True).returncode, 2)
        for tail, code, outcome in (("", 0, "sampled"), (FALLBACK, 1, "failed"), ("partial", 1, "failed")):
            self.append(tail)
            before = self.log.read_bytes()
            process = subprocess.run([*args, "--drained"], capture_output=True)
            self.assertEqual(process.returncode, code)
            self.assertEqual(json.loads(process.stdout)["outcome"], outcome)
            self.assertEqual(self.log.read_bytes(), before)
            self.assertFalse(self.flag.exists())
