"""Change one observation at a time in a one-slot retirement."""
from dataclasses import replace
from unittest import TestCase

from tests.library.busy_timeline import Event, inspect, MS


def event(ms, name, value=0, extra=0):
    return Event(ms * MS, 0, 8101, name, value, extra)


class Timeline(TestCase):
    def setUp(self):
        self.trace = dict(
            mode="late", clients=[dict(port=8101, sends=[MS, 120 * MS], replies=[7 * MS])],
            first=dict(index=0, number=1, failed=121 * MS, error="AssertionError(b'')"),
            waiter=dict(port=8102))
        self.rows = [
            event(0, "accept"), event(2, "read", 37), event(3, "resume"),
            event(4, "respond"), event(5, "replied"), event(6, "idle", 6),
            Event(105 * MS, -1, 0, "queued", 0, 0), event(107, "candidate", 6, 106),
            event(108, "retire", 6, 6), event(109, "shutdown"), event(110, "read"),
            event(111, "resume"), event(112, "close"), event(113, "release"),
            Event(114 * MS, 0, 8102, "accept", 0, 0), Event(115 * MS, 0, 8102, "respond", 0, 0),
        ]

    def change(self, name, **kw):
        self.rows = [replace(e, **kw) if e.name == name else e for e in self.rows]

    def reject(self):
        with self.assertRaises(ValueError):
            inspect(self.trace, self.rows)

    def test_publication_order_does_not_determine_time(self):
        result = inspect(self.trace, reversed(self.rows))
        self.assertEqual(result["scan"] - result["stamp"], 100)

    def test_stale_selection(self):
        for later in (event(9, "resume"), event(10, "idle", 10)):
            with self.subTest(event=later):
                with self.assertRaisesRegex(ValueError, "idle interval"):
                    inspect(self.trace, self.rows + [later])

    def test_empty_read_before_previous_response(self):
        self.rows = [event(3, "read") if e.name == "read" and not e.value else e for e in self.rows]
        self.reject()

    def test_wrong_slot(self):
        self.change("retire", slot=1)
        self.reject()

    def test_missing_queue_observation(self):
        self.rows = [e for e in self.rows if e.name != "queued"]
        self.reject()

    def test_early_retirement(self):
        self.change("candidate", extra=105)
        self.reject()

    def test_stamp_does_not_match_sample(self):
        self.change("idle", ns=7 * MS)
        self.reject()

    def test_compare_exchange_lost(self):
        self.change("retire", extra=-1)
        self.reject()

    def test_send_before_close_is_not_late_control(self):
        self.trace["clients"][0]["sends"][1] = 111 * MS
        self.reject()
