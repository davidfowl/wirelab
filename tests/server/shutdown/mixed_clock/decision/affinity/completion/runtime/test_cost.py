"""Keep timeout failures, missing samples and clock controls visible."""
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from ..... import capture
from .cost import compare
from .late import verify
from .replay import replay
from .test_runtime import load


class Cost(TestCase):
    def test_incomplete(self):
        both, cpu = load("cost/both.jsonl"), load("cost/cpu.jsonl")
        with self.assertRaisesRegex(ValueError, "incomplete worker trace"):
            replay(cpu)
        results = compare(both, cpu)
        self.assertEqual([r["samples"] for r in results], [6] * 11 + [0] + [6] * 4)
        self.assertIn("2787.8 ms", results[11]["result"])
        self.assertEqual(sum(r["result"] == "passed" for r in results), 15)

    def test_incomplete_still_needs_overlap(self):
        both, cpu = load("cost/both.jsonl"), load("cost/cpu.jsonl")
        r = cpu[3]["portable"]["3"]
        r["after"]["blood"] = r["before"]["blood"]
        with self.assertRaisesRegex(ValueError, "no compiler progress"):
            compare(both, cpu)

    def test_delay_failure(self):
        with self.assertRaisesRegex(ValueError, "delay controls"):
            replay(load("cost/cpu-controls.jsonl"), controls=True)
        for file in ("alone", "both-controls"):
            self.assertEqual(len(replay(load("cost/" + file + ".jsonl"), controls=True)), 7)

    def test_late_observer(self):
        row, = load("cost/late.jsonl")
        verify(row)
        verify(load("cost/late-review.jsonl")[0])
        row["verdict"]["restart"] = True
        with self.assertRaisesRegex(ValueError, "missing portable failure"):
            verify(row)

    def test_preserve_elapsed_failure(self):
        row, = load("cost/late.jsonl")
        error = TimeoutError(row["verdict"]["error"])
        def line(name, fields):
            return name + " " + " ".join(f"{k}={v}" for k, v in fields.items())
        dump = [line("clock", row["clock"]), *(line("writer", w) for w in row["writers"])]
        with (patch.object(capture.shutdown, "schedule", side_effect=error),
              patch.object(capture, "TemporaryFile", return_value=StringIO("\n".join(dump)))):
            saved = capture.trial("unused", "none")
        self.assertEqual(saved["verdict"], row["verdict"])
        self.assertEqual(saved["writers"], row["writers"])
        with patch.object(capture.shutdown, "schedule", side_effect=error):
            with self.assertRaisesRegex(TimeoutError, "exceeded grace"):
                capture.trial("unused", "none")
