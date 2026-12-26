"""Do not count an incomplete build comparison or hide a portable failure."""
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from .build_load import measure, shutdown
from .load_results import validate
from .replay import MISMATCH


class BuildLoad(TestCase):
    def test_missing_dump_keeps_failure(self):
        for traced in (False, True):
            failure = shutdown.WriterMismatch(MISMATCH, {"writer": 2, "reports": [["interrupted 3", 1100]]})
            with patch.object(shutdown, "schedule", side_effect=failure):
                row = measure("unused", traced, {})
            self.assertEqual(row["verdict"]["error"], MISMATCH)
            self.assertEqual(row["observation"], failure.observation)

    def test_archive(self):
        for filename in ("build_load.jsonl", "repeat_load.jsonl"):
            path = Path(__file__).with_name(filename)
            *rows, summary = map(json.loads, path.read_text().splitlines())
            validate(rows, summary)
            with self.assertRaisesRegex(ValueError, "incomplete build"):
                validate(rows[:-1], summary)
            active = next(r for r in rows if r["phase"] == "during")
            active["after"]["rattle"] = active["before"]["rattle"]
            with self.assertRaisesRegex(ValueError, "build progress"):
                validate(rows, summary)
