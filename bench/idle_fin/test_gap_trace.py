"""Controls for the native short-receive experiment. No tracer required."""
from contextlib import contextmanager
import unittest
from unittest.mock import patch

from bench.idle_fin.gap_trace import GET, LAST, Inconclusive, check_short, measure, requests
from tests.library.head_timeline import Event

ARM = Event(0, "armed", 100_000)
AGAIN = Event(0, "EAGAIN")
POLL = Event(0, "poll", 9_890_000)
READY = Event(0, "ready")
REARM = Event(0, "armed", 9_700_000)
DIRECT = [ARM]
RETRY = [ARM, AGAIN, POLL, READY, REARM]


def fixture(*waits):
    events = [Event(0, "accepted")]
    for i, wait in enumerate(waits):
        events.extend(wait)
        events.append(Event(0, "read", len(LAST if i == len(waits) - 1 else GET)))
    events.append(Event(0, "FIN"))
    return events


def replay(initial=DIRECT, prompt=DIRECT, boundary=DIRECT, fallback=RETRY, sent=0):
    rows = [dict(target_ms=0, gap_ms=sent), dict(target_ms=100, gap_ms=100.1),
            dict(target_ms=300, gap_ms=301)]
    paths = requests(fixture(initial, prompt, boundary, fallback), len(rows) + 1)
    check_short(paths, rows)


class GapTrace(unittest.TestCase):
    def test_boundary_allows_either_wait(self):
        replay(boundary=DIRECT)
        replay(boundary=RETRY)

    def test_counts_alone_cannot_establish_order_or_duration(self):
        for wait in ([ARM, AGAIN, ARM, AGAIN, POLL, READY, REARM],
                     [POLL, READY, ARM],
                     [ARM, AGAIN, POLL, READY, POLL, READY, REARM],
                     [ARM, POLL, READY, AGAIN, REARM],
                     [ARM, AGAIN, READY, POLL, REARM],
                     [Event(0, "armed", 99_999), AGAIN, POLL, READY, REARM]):
            with self.subTest(wait=wait), self.assertRaises(AssertionError):
                replay(boundary=wait)
        with self.assertRaises(AssertionError):
            replay(initial=[Event(0, "armed", 100_001)])

    def test_only_reuse_witnesses_count(self):
        with self.assertRaisesRegex(Inconclusive, "prompt"):
            replay(prompt=RETRY)
        with self.assertRaisesRegex(Inconclusive, "fallback"):
            replay(initial=RETRY, fallback=DIRECT)
        with self.assertRaisesRegex(Inconclusive, "prompt"):
            replay(sent=150)

    def test_wire_timeout_is_distinct_from_missing_shutdown_trace(self):
        @contextmanager
        def missing_shutdown(*args, **kwargs):
            yield ("127.0.0.1", 1), "synthetic"
            raise TimeoutError("missing worker shutdown trace")

        with patch("bench.idle_fin.gap_trace.trace", missing_shutdown), \
                patch("bench.idle_fin.gap_trace.exercise", return_value=(1, [])) as client:
            with self.assertRaises(Inconclusive):
                measure(None, 1)
            client.side_effect = TimeoutError("missing response")
            with self.assertRaises(TimeoutError):
                measure(None, 1)

    def test_trace_loss_is_inconclusive(self):
        good = fixture(DIRECT, RETRY)
        for events in (good[1:], good[:-1], good[:-2] + good[-1:],
                       fixture(DIRECT, [ARM, AGAIN, POLL, REARM]),
                       fixture(DIRECT, [Event(0, "read", 2)])):
            with self.subTest(events=events), self.assertRaises(Inconclusive):
                requests(events, 2)
        with self.assertRaises(Inconclusive):
            replay(prompt=[])


if __name__ == "__main__":
    unittest.main()
