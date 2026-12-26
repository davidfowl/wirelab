"""Post-failure diagnostics share the portable stop deadline and never retry."""
from unittest import TestCase
from unittest.mock import patch

from .capture import drain_reports


class DrainReports(TestCase):
    def drain(self, seen, pending, *, now=1, elapsed=0):
        proc = object()
        lines = [[name, i] for i, name in enumerate(seen, 1)]
        remaining = iter(pending)

        def receive(child, expected, *, deadline):
            nonlocal now
            self.assertIs(child, proc)
            self.assertEqual(expected, "remaining reports")
            self.assertEqual(deadline, 2)
            item = next(remaining, None)
            self.assertIsNotNone(item, "unexpected extra read")
            now += elapsed
            if isinstance(item, Exception):
                raise item
            lines.append([item, len(lines) + 1])
            return item.encode("ascii")

        with patch("time.monotonic", side_effect=lambda: now):
            drain_reports(proc, lines, 2, receive)
        self.assertEqual(list(remaining), [], "missing read")
        self.assertEqual(lines[:len(seen)], [[name, i] for i, name in enumerate(seen, 1)])
        return [name for name, _ in lines[len(seen):]]

    def test_short_write(self):
        pending = ["interrupted 3", "interrupted 2", "interrupted 1", "stopped TimedOut 0"]
        self.assertEqual(self.drain(["draining"], pending), pending)

    def test_late_completion_uses_only_remaining_reports(self):
        seen = ["draining", "written 2", "written 3"]
        pending = ["interrupted 1", "stopped TimedOut 0"]
        self.assertEqual(self.drain(seen, pending, elapsed=0.25), pending)

    def test_stop_ends_drain_even_with_missing_reports(self):
        self.assertEqual(self.drain(["draining"], ["stopped TimedOut 0"]), ["stopped TimedOut 0"])

    def test_five_line_limit_includes_prior_lines(self):
        seen = ["draining", "written 2", "written 3", "interrupted 1"]
        self.assertEqual(self.drain(seen, ["interrupted 1"]), ["interrupted 1"])

    def test_no_read_at_or_after_deadline(self):
        for now in (2, 3):
            with self.subTest(now=now):
                self.assertEqual(self.drain(["draining"], [], now=now), [])

    def test_deadline_checked_again_after_each_read(self):
        self.assertEqual(self.drain(["draining"], ["written 2"], elapsed=1), ["written 2"])

    def test_diagnostic_failure_keeps_prior_lines(self):
        for error in (ValueError(), OSError(), TimeoutError()):
            with self.subTest(error=type(error)):
                pending = ["interrupted 2", error]
                self.assertEqual(self.drain(["draining"], pending), ["interrupted 2"])
