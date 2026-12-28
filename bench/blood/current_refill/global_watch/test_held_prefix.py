"""Challenge the client timeline without changing the recorded verdicts."""
import json
from pathlib import Path
import unittest

from . import held_prefix as held

HERE = Path(__file__).parent


class HeldPrefix(unittest.TestCase):
    def test_capture(self):
        for suffix in ("", "-reverse"):
            path = HERE / ("armed-held" + suffix + ".jsonl")
            self.assertEqual(held.replay(path, bool(suffix)), 0)

    def test_controls(self):
        row = json.loads((HERE / "armed-held.jsonl").read_text().splitlines()[0])
        for field, value in (
            ("end", row["begin"] + 199_999_999),
            ("suffix", row["end"] - 1),
            ("verified", row["start"] + 1_000_000_000),
            ("survivors", 6),
            ("sha256", held.PINS["armed"]),
            ("failure", "premature EOF"),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                held.validate({**row, field: value}, "1", "reply")
