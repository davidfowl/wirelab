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
        for filename in ("build_load.jsonl", "repeat_load.jsonl", "native_load.jsonl"):
            path = Path(__file__).with_name(filename)
            *rows, summary = map(json.loads, path.read_text().splitlines())
            validate(rows, summary)
            with self.assertRaisesRegex(ValueError, "incomplete build"):
                validate(rows[:-1], summary)
            active = next(r for r in rows if r["phase"] == "during")
            active["after"]["rattle"] = active["before"]["rattle"]
            with self.assertRaisesRegex(ValueError, "build progress"):
                validate(rows, summary)

    def ordinary_episode(self):
        path = Path(__file__).with_name("build_load.jsonl")
        *rows, summary = map(json.loads, path.read_text().splitlines())
        return rows, summary

    def test_same_thread_across_both_reads(self):
        for counter in (1, 2):
            rows, summary = self.ordinary_episode()
            client = rows[0]["client"]
            client["2"][1][counter] = client["3"][0][counter] + 1
            with self.assertRaisesRegex(ValueError, "backwards schedstat"):
                validate(rows, summary)

    def test_both_reads_share_the_portable_start(self):
        for traced in (False, True):
            rows, summary = self.ordinary_episode()
            row = next(r for r in rows if r["traced"] is traced and r["phase"] == "during")
            eof = row["verdict"]["reader_eof_ms"]
            # Preserve the order and thresholds but claim the second
            # socket reached EOF at the time of the third.
            eof[1] = eof[2]
            with self.assertRaisesRegex(ValueError, "common stop"):
                validate(rows, summary)

    def test_paused_reader_cannot_finish_after_restart(self):
        for traced in (False, True):
            rows, summary = self.ordinary_episode()
            row = next(r for r in rows if r["traced"] is traced)
            row["verdict"]["reader_eof_ms"][0] = 10_000
            with self.assertRaisesRegex(ValueError, "common stop"):
                validate(rows, summary)

    def test_stop_time_precedes_resuming_paused_socket(self):
        rows, summary = self.ordinary_episode()
        row = next(r for r in rows if r["traced"])
        row["verdict"]["stop_ms"] += 100
        row["verdict"]["reader_eof_ms"][0] += 100
        with self.assertRaisesRegex(ValueError, "common stop"):
            validate(rows, summary)
