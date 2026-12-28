"""Keep the release check sensitive to workers, queues and clients independently."""
import json
from pathlib import Path
import unittest

from .report import validate


class PressureTests(unittest.TestCase):
    def setUp(self):
        archive = Path(__file__).with_name("pressure.jsonl")
        self.header, *self.trials = map(json.loads, archive.read_text().splitlines())

    def test_archive(self):
        validate(self.header, self.trials)

    def test_missing_rollback(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            validate(self.header, self.trials[:-1])

    def test_omitted_library(self):
        del next(iter(self.header["builds"].values()))["csharp/Http11.dll"]
        with self.assertRaisesRegex(ValueError, "artifact list"):
            validate(self.header, self.trials)

    def test_mislabelled_revision(self):
        revision, files = self.header["builds"].popitem()
        self.header["builds"][revision[:8] + "0" * 32] = files
        with self.assertRaisesRegex(ValueError, "revisions"):
            validate(self.header, self.trials)

    def test_fresh_success_hides_lost_peer(self):
        first = self.trials[0]
        self.assertTrue(first["retain"])
        self.assertEqual(first["fresh"], "B")
        first["queued"][1] = "reset"
        with self.assertRaisesRegex(ValueError, "original clients"):
            validate(self.header, self.trials)

    def test_empty_queue_control(self):
        self.trials[0]["full"]["depth"] = 0
        with self.assertRaisesRegex(ValueError, "overflow"):
            validate(self.header, self.trials)

    def test_exit_before_ready(self):
        self.trials[0]["primary"] = 1
        with self.assertRaisesRegex(ValueError, "primary exit"):
            validate(self.header, self.trials)


class CandidateTests(unittest.TestCase):
    def setUp(self):
        records = Path(__file__).resolve().parents[4] / "evidence/server_build"
        self.records = records, records / "f6bc52f2"
        archive = Path(__file__).with_name("ca6abbd3-f6bc52f2.jsonl")
        self.header, *self.rows = map(json.loads, archive.read_text().splitlines())

    def test_candidate(self):
        self.assertEqual(len(validate(self.header, self.rows, self.records)), 32)

    def test_wrong_pair(self):
        with self.assertRaisesRegex(ValueError, "pinned revisions"):
            validate(self.header, self.rows, self.records[::-1])

    def test_same_build_twice(self):
        with self.assertRaisesRegex(ValueError, "two distinct"):
            validate(self.header, self.rows, self.records[:1] * 2)

    def test_other_library_before_and_after(self):
        # Matching hashes across the restart do not tie the run to the server suite.
        for builds in (self.header["builds"], self.rows[-1]["after"]):
            next(iter(builds.values()))["csharp/Http11.dll"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "different Http11.dll"):
            validate(self.header, self.rows, self.records)

    def test_all_replies_but_missing_final_hashes(self):
        with self.assertRaisesRegex(ValueError, "final artifact"):
            validate(self.header, self.rows[:-1], self.records)

    def test_binary_changed_during_rollback(self):
        next(iter(self.rows[-1]["after"].values()))["blood"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "final artifact"):
            validate(self.header, self.rows, self.records)

    def test_omitted_reverse_order(self):
        self.header["rounds"] = 1
        with self.assertRaisesRegex(ValueError, "recovery orders"):
            validate(self.header, self.rows[:16] + self.rows[-1:], self.records)
