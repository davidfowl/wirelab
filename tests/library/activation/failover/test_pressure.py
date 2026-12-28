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
