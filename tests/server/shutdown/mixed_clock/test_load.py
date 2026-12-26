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

    def test_old_rounding_ambiguity(self):
        # Pair 3, ordinary build. The two client samples are 98,168 ns
        # apart. The legacy data lack a closer bound on the stop origin.
        path = Path(__file__).with_name("repeat_load.jsonl")
        *rows, summary = map(json.loads, path.read_text().splitlines())
        eof = rows[4]["verdict"]["reader_eof_ms"]
        self.assertEqual(eof[1:], [117.0, 203.4])
        eof[1] = eof[2]
        validate(rows, summary)  # Still ambiguous. No invented timestamps.

    def test_missing_dump_keeps_read_clocks(self):
        from io import BytesIO

        def fail(*args, **kwargs):
            shutdown.read_writer(BytesIO(b"2"), 2, False, 1.0, 1000, 0)
        with patch.object(shutdown, "schedule", side_effect=fail):
            row = measure("unused", False, {}, detail=True)
        self.assertEqual(row["verdict"]["type"], "ShortWrite")
        self.assertEqual(row["observation"]["received_bytes"], 1)
        self.assertEqual(len(row["portable"]["2"]["stamps"]), 2)
        self.assertNotIn("3", row["portable"])

    def detailed_episode(self):
        path = Path(__file__).with_name("origin_load.jsonl")
        *rows, summary = map(json.loads, path.read_text().splitlines())
        validate(rows, summary)
        return rows, summary

    def test_clock_cannot_disappear(self):
        rows, summary = self.detailed_episode()
        del rows[0]["portable"]
        with self.assertRaisesRegex(ValueError, "missing portable clock"):
            validate(rows, summary)

    def test_changed_origin(self):
        rows, summary = self.detailed_episode()
        rows[1]["portable"]["1"]["origin"] += 0.000001
        with self.assertRaisesRegex(ValueError, "different portable origin"):
            validate(rows, summary)

    def test_rounding_inside_read_window(self):
        rows, summary = self.detailed_episode()
        # An earlier EOF still inside the ordinary reader's sampling window.
        eof = rows[0]["verdict"]["reader_eof_ms"]
        eof[1] = round(eof[1] - 0.1, 1)
        with self.assertRaisesRegex(ValueError, "copied portable EOF"):
            validate(rows, summary)
        # Confirm all the previous range checks would accept this history.
        for row in rows:
            del row["portable"]
        del summary["clocks"]
        validate(rows, summary)

    def test_compiler_tick_regression_between_reads(self):
        rows, summary = self.detailed_episode()
        row = next(row for row in rows if row["phase"] == "during")
        clocks = row["portable"]
        clocks["2"]["after"]["rattle"] = row["after"]["rattle"]
        clocks["3"]["before"]["rattle"] = row["before"]["rattle"]
        with self.assertRaisesRegex(ValueError, "inconsistent build counters"):
            validate(rows, summary)

    def test_third_report_crosses_portable_deadline(self):
        rows, summary = self.detailed_episode()
        row = rows[1]
        # Before the trace deadline but after the actual portable one.
        row["lines"][2][1] = row["start"] + 999_999_999
        with self.assertRaisesRegex(ValueError, "report outside grace"):
            validate(rows, summary)
