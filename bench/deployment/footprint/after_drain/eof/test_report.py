"""Negative controls for the independent EOF and drain observations."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import report


class Close(TestCase):
    def setUp(self):
        with (report.HERE / "trials.jsonl").open() as log:
            next(log)
            self.stock, self.skip, self.mutant = map(json.loads, log)

    def test_cannot_skip_on_readiness(self):
        self.mutant["arm"] = "skip"
        with self.assertRaisesRegex(ValueError, "socket observations"):
            report.validate(self.mutant)

    def test_missing_confirmation(self):
        self.skip["groups"][0]["confirmed"] -= 1
        with self.assertRaisesRegex(ValueError, "missing pre-FIN EOF"):
            report.validate(self.skip)

    def test_deferred_drain(self):
        self.skip["half"]["server"]["discarded"] = 0
        with self.assertRaisesRegex(ValueError, "late input"):
            report.validate(self.skip)

    def test_missing_peer(self):
        self.stock["groups"][1]["drained"] -= 1
        with self.assertRaisesRegex(ValueError, "disconnect count"):
            report.validate(self.stock)

    def test_fin_before_eof(self):
        self.skip["half"]["client"]["marks"] = ["ready", "fin", "eof", "skip"]
        with self.assertRaisesRegex(ValueError, "socket observations"):
            report.validate(self.skip)
        # Keep every final count but feed the altered order to Vigil directly.
        with TemporaryDirectory() as work:
            path = Path(work) / "wrong.trace"
            path.write_text(report.render([self.skip]))
            result = subprocess.run(["vigil/bin/vigil", "judge", report.MODEL, path, "--unit", "ms"],
                                    text=True, capture_output=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("order", result.stdout + result.stderr)
