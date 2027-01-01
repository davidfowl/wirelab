"""Replay the recorded controller losses and reject altered ones. Starts no server."""
from contextlib import redirect_stderr
import copy
import gzip
from io import StringIO
import json
from pathlib import Path
from unittest import TestCase

from . import loss

HERE = Path(__file__).parent / "loss"


def records(name):
    path = HERE / f"{name}.json"
    return json.loads(path.read_bytes() if path.exists() else gzip.decompress((HERE / f"{name}.json.gz").read_bytes()))


class Loss(TestCase):
    def validate(self, name, rows):
        with redirect_stderr(StringIO()):
            return loss.validate(name, rows)

    def test_replay(self):
        for name in loss.CHECKS:
            with self.subTest(name=name):
                self.assertEqual(self.validate(name, records(name)), (HERE / f"{name}.trace").read_text())

    def test_reject_altered_records(self):
        for name in loss.CHECKS:
            rows = records(name)
            wrong_count, wrong_build, no_attempt = (copy.deepcopy(rows) for _ in range(3))
            wrong_count[0]["outcomes"][1]["Completed"] -= 1
            wrong_build[0]["builds"].reverse()
            no_attempt[1]["attempts"].pop()
            for change, altered in dict(count=wrong_count, build=wrong_build, attempt=no_attempt).items():
                with self.subTest(name=name, change=change), self.assertRaises((ValueError, KeyError)):
                    self.validate(name, altered)
