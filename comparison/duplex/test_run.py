"""Offline controls for the twelve retained-build exchanges."""
import subprocess
from unittest import TestCase
from unittest.mock import patch

from . import run


class Results(TestCase):
    def setUp(self):
        self.rows = run.matrix()
        for row in self.rows:
            row.update(steps=["continue", "ack", "complete", "reused"], exit=0, status="passed")
        run.validate(self.rows)

    def test_missing_or_repeated_case(self):
        for rows in (self.rows[:-1], self.rows[:-1] + self.rows[:1]):
            with self.assertRaises(ValueError):
                run.validate(rows)

    def test_exchange_requires_order_and_clean_exit(self):
        for code, steps in [(1, run.STEPS), (0, run.STEPS[:-1]), (0, ["continue", "complete", "ack", "reused"])]:
            with self.subTest(code=code, steps=steps):
                result = subprocess.CompletedProcess([], code, ("\n".join(steps) + "\n").encode())
                with patch.object(run.duplex, "host"), patch.object(run.subprocess, "run", return_value=result):
                    run.exchange(self.rows[0], ["client"])
                self.assertEqual(self.rows[0]["status"], "failed")
                with self.assertRaises(ValueError):
                    run.validate(self.rows)

    def test_reuse_cannot_turn_a_wrong_trailer_count_into_success(self):
        steps = ["continue", "ack", "request-trailers:0", "response-trailer", "reused"]
        for code in (1, 0):
            with self.subTest(exit=code):
                row = self.rows[1]
                self.assertEqual(row["framing"], "chunked")
                result = subprocess.CompletedProcess([], code, ("\n".join(steps) + "\n").encode())
                with patch.object(run.duplex, "host"), patch.object(run.subprocess, "run", return_value=result):
                    run.exchange(row, ["client"])
                self.assertEqual(row["steps"], steps)
                self.assertEqual(row["status"], "failed")
                with self.assertRaises(ValueError):
                    run.validate(self.rows)

    def test_timeout_preserves_last_observation(self):
        timeout = subprocess.TimeoutExpired([], 15, output=b"continue\n")
        row = run.matrix()[0]
        with patch.object(run.duplex, "host"), patch.object(run.subprocess, "run", side_effect=timeout):
            run.exchange(row, ["client"])
        self.assertEqual(row["steps"], ["continue"])
        self.assertEqual(row["status"], "timeout")
