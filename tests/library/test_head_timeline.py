"""Deterministic timer controls for paths chosen by worker scheduling in #348."""
import unittest

from tests.library.head_timeline import Event, GET, PARTIAL, check_probe_controls, verify


def arm(us, timeout=100_000):
    return Event(us, "armed", timeout)


def reply(us):
    return [Event(us, "read", len(GET)), Event(us + 1, "write"), Event(us + 2, "Completed")]


ACCEPT = Event(0, "accepted")
CLIENT = [Event(1, "sending")]
PROMPT = [ACCEPT, arm(1), *reply(2)]
END = [Event(300_000, "EOF"), Event(300_001, "FIN")]


class ProbeTests(unittest.TestCase):
    def test_same_session_accepts_old_and_new_traces(self):
        for extra in ([], [arm(5)]):
            trace = PROMPT + extra + END
            verify("prompt", trace, CLIENT)
            check_probe_controls("prompt", trace, CLIENT)

    def test_a_new_socket_needs_its_own_timeout(self):
        for moved in ([], [Event(1, "parted")]):
            with self.assertRaisesRegex(AssertionError, "missing first-byte probe setup"):
                verify("prompt", [ACCEPT, *moved, *reply(2)] + END, CLIENT)

    def test_a_handoff_keeps_the_timeout_of_the_socket(self):
        for extra in ([], [arm(6)]):
            trace = [*PROMPT, Event(5, "parted"), *extra, *END]
            verify("prompt", trace, CLIENT)
            check_probe_controls("prompt", trace, CLIENT)

    def test_a_timeout_left_by_a_body_or_a_short_wait_is_not_a_probe(self):
        for moved in ([], [Event(6, "parted")]):
            for left in (300_000, 40_000):
                with self.assertRaisesRegex(AssertionError, "wrong first-byte"):
                    verify("prompt", [ACCEPT, arm(1), Event(2, "read", len(GET)), arm(3, left), Event(4, "write"),
                                      Event(5, "Completed"), *moved, *END], CLIENT)

    def test_short_wait_must_change_on_new_request(self):
        resumed = [ACCEPT, Event(1, "parted"), arm(2, 40_000), *reply(3)]
        verify("prompt", resumed + [arm(6)] + END, CLIENT)
        for extra in ([], [arm(6, 40_000)], [arm(6, 0)], [arm(6, 100_001)]):
            with self.assertRaisesRegex(AssertionError, "wrong first-byte"):
                verify("prompt", resumed + extra + END, CLIENT)

    def test_interruption_uses_read_entry(self):
        failed = [*PROMPT, Event(90_001, "EINTR", entered=90_000, injected=True)]
        for extra in ([], [arm(140_000)]):
            verify("interrupted", failed + extra + reply(140_000) + END, CLIENT)
        with self.assertRaisesRegex(AssertionError, "missing injected delay"):
            verify("interrupted", failed + reply(139_999) + END, CLIENT)

    def test_interruption_cannot_lengthen_a_short_probe(self):
        failed = [*PROMPT, Event(5, "parted"), arm(6, 80_000), Event(8, "EINTR", entered=7, injected=True)]
        with self.assertRaisesRegex(AssertionError, "wrong repeated probe"):
            verify("interrupted", failed + [arm(50_007, 80_001)] + reply(50_008) + END, CLIENT)

    def test_a_second_worker_may_use_the_timeout_it_finds(self):
        first = [*PROMPT, Event(6, "EAGAIN", entered=5, injected=True), Event(100_005, "parted")]
        second = [*first, arm(100_006), *reply(100_007), Event(100_011, "EAGAIN", entered=100_010, injected=True),
                  Event(200_010, "parted")]
        for extra in ([], [arm(200_011)]):
            verify("probe elapsed", second + extra + END, CLIENT)
        short = [*first, arm(100_006, 40_000), *reply(100_007), Event(100_011, "parted")]
        with self.assertRaisesRegex(AssertionError, "wrong first-byte"):
            verify("probe elapsed", short + END, CLIENT)
        with self.assertRaisesRegex(AssertionError, "wrong repeated probe"):
            verify("probe elapsed", second + [arm(200_011, 100_001)] + END, CLIENT)

    def test_body_phase_requires_its_own_timer(self):
        trace = [ACCEPT, arm(1), Event(2, "read", len(PARTIAL)), Event(300_005, "EAGAIN", entered=4),
                 Event(300_006, "BodyTimeout"), Event(300_007, "FIN")]
        verify("body deadline", trace[:3] + [arm(3, 300_000)] + trace[3:], CLIENT)
        with self.assertRaisesRegex(AssertionError, "body deadline got"):
            verify("body deadline", trace, CLIENT)

    def test_direct_park_bounds_the_body_but_cannot_witness_injection(self):
        prefix = [ACCEPT, arm(1), Event(2, "read", len(PARTIAL)), Event(1_002, "parted")]
        end = [Event(300_002, "parted"), Event(300_002, "BodyTimeout"), Event(300_003, "FIN")]
        verify("body deadline", prefix + end, CLIENT, buffered=True)
        with self.assertRaisesRegex(AssertionError, "early host timeout got"):
            verify("early host timeout", prefix + end, CLIENT, buffered=True)
        with self.assertRaisesRegex(AssertionError, "inconclusive body timer origin"):
            verify("body deadline", prefix[:3] + [Event(1_003, "parted")] + end, CLIENT, buffered=True)

    def test_buffered_timeout_requires_the_right_read(self):
        prefix = [ACCEPT, arm(1), Event(2, "read", len(PARTIAL)), arm(3)]
        end = [Event(105_000, "parted"), Event(300_004, "parted"),
               Event(300_005, "BodyTimeout"), Event(300_007, "FIN")]
        real = Event(100_005, "EAGAIN", entered=5)
        early = Event(6, "EAGAIN", entered=5, injected=True)
        verify("body deadline", prefix + [real] + end, CLIENT, buffered=True)
        verify("early host timeout", prefix + [early] + end, CLIENT, buffered=True)
        with self.assertRaisesRegex(AssertionError, "wrong body timeout source"):
            verify("early host timeout", prefix + [real] + end, CLIENT, buffered=True)
        with self.assertRaisesRegex(AssertionError, "wrong body wait duration"):
            verify("body deadline", prefix + [Event(6, "EAGAIN", entered=5)] + end, CLIENT, buffered=True)
