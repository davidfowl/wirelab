"""Preserve each failing order and exercise controls against native traces."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import TestCase

from .control import records, verify_waits
from .trial import GUARD, RECORDED, bursts, short

HERE = Path(__file__).parent
PINS = dict(guard=GUARD, stage=RECORDED["stage"])


class Guard(TestCase):
    def test_misses(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(1, bursts(HERE/"forward", None, PINS, False))
            self.assertEqual(1, bursts(HERE/"reverse", None, PINS, True))
            self.assertEqual(1, short(HERE/"short", None, PINS))

    def test_wrong_order(self):
        with self.assertRaisesRegex(ValueError, "trial order"):
            bursts(HERE/"reverse", None, PINS, False)

    def test_single_worker_returns_pages(self):
        row, = records(HERE/"controls"/"waits.jsonl")
        verify_waits(row, GUARD)
        log = row["waits"][0][0]
        log.insert(log.index(["wait", 500, 0]) + 1, ["munmap", 4608 * 1024])
        with self.assertRaises(ValueError):
            verify_waits(row, GUARD)
