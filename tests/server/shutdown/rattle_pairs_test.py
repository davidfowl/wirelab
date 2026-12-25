"""Observer controls for native Rattle paired shutdown. No toolchain needed."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tests.server.shutdown import rattle_pairs as probe


class Trace(TestCase):
    def trial(self, trace, passed=False):
        row = dict(passed=True) if passed else dict(passed=False, error="short write", received_bytes=42)
        with TemporaryDirectory() as tmp:
            traces = Path(tmp) / "traces"

            def observe(*args):
                if trace is not None:
                    (traces / "1-0.trace").write_text(trace)
                yield row.copy()

            output = StringIO()
            with (patch("sys.argv", ["probe", "--traces", str(traces)]),
                  patch.object(probe, "pairs", return_value=[(0, 1, False)]),
                  patch.object(probe.shutdown, "observe_cases", observe),
                  redirect_stdout(output), self.assertRaises(SystemExit) as status):
                probe.main()
            result = json.loads(output.getvalue())
            self.assertEqual(status.exception.code, int(not passed or "trace_error" in result))
            self.assertEqual(row, {k: result[k] for k in row})
            return result

    def test_first_calls_before_restart(self):
        result = self.trial("1 100.000001 shutdown(4, SHUT_RD) = 0\n"
                            "2 101.000000 shutdown(6, SHUT_RDWR) = 0\n"
                            "1 90.000000 shutdown(4, SHUT_RD) = 0\n", passed=True)
        self.assertEqual(result["interrupt_ms"], 999.999)

    def test_missing_or_unreadable_timestamp_preserves_short_write(self):
        for trace in (None, "", "1 invalid shutdown(4, SHUT_RD) = 0\n"
                               "2 101.000000 shutdown(6, SHUT_RDWR) = 0\n"):
            with self.subTest(trace=trace):
                self.assertTrue(self.trial(trace)["trace_error"])

    def test_backwards_clock_invalidates_trace_only(self):
        result = self.trial("1 100.000001 shutdown(4, SHUT_RD) = 0\n"
                            "2 100.000000 shutdown(6, SHUT_RDWR) = 0\n", passed=True)
        self.assertIn("reversed", result["trace_error"])
        self.assertNotIn("interrupt_ms", result)

    def test_interruption_before_listener_is_not_paired_with_restart(self):
        result = self.trial("2 99.999999 shutdown(6, SHUT_RDWR) = 0\n"
                            "1 100.000000 shutdown(4, SHUT_RD) = 0\n")
        self.assertIn("before listener", result["trace_error"])
