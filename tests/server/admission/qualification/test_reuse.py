from dataclasses import replace
import unittest

from tests.library.busy_timeline import Event
from . import reuse


class Join(unittest.TestCase):
    def setUp(self):
        self.peer = dict(port=1, sends=list(range(10, 420, 10)), sent=list(range(21, 421, 10)),
                         verified=list(range(24, 424, 10)), replies=list(range(16, 426, 10)),
                         announced=[1], reconnected=[[1, 2]])
        self.trace = dict(clients=[self.peer], waiter=dict(port=3, connected=21, received=39))
        self.events = [Event(t, 0, port, "accept", 0, 0) for t, port in [(5, 1), (29, 3), (30, 2)]]
        for index, start in enumerate(self.peer["sends"]):
            port = 1 if index <= 1 else 2
            self.events.extend([Event(start+2, 0, port, "respond", 0, 0),
                                Event(start+5, 0, port, "replied", int(index == 1), 0)])
        self.events.extend([Event(31, 0, 3, "respond", 0, 0), Event(32, 0, 3, "replied", 0, 0)])

    def test_closing_reply_belongs_to_old_socket(self):
        self.assertEqual(reuse.dispatch(self.trace, self.events), 42)
        self.assertEqual(reuse.client_counts(self.trace)["reconnects"], 1)

    def test_port_is_last_replacement_strictly_before_request(self):
        # All 256 announcement schedules in the first eight follow-ups.
        # Use the independent prefix definition in Reuse.lean.
        for mask in range(256):
            ends = [n for n in range(1, 9) if mask & (1 << (n - 1))]
            changes = [[n, 10 + n] for n in ends]
            self.peer.update(announced=ends, reconnected=changes)
            expected = [next((p for n, p in reversed(changes) if n < i), 1)
                        for i in range(41)]
            self.assertEqual([p for p, *_ in reuse.requests(self.trace)], expected)

    def test_silent_reconnect(self):
        self.peer["announced"] = []
        with self.assertRaisesRegex(ValueError, "announced"):
            reuse.dispatch(self.trace, self.events)

    def test_unannounced_end(self):
        self.events[6] = replace(self.events[6], value=0)
        with self.assertRaisesRegex(ValueError, "closing reply"):
            reuse.dispatch(self.trace, self.events)

    def test_duplicate_port(self):
        self.peer["reconnected"] = [[1, 3]]
        with self.assertRaisesRegex(ValueError, "replacement"):
            reuse.dispatch(self.trace, self.events)

    def test_missing_closing_reply(self):
        del self.events[6]
        with self.assertRaises(ValueError):
            reuse.dispatch(self.trace, self.events)

    def test_wrong_connection(self):
        self.events[5] = replace(self.events[5], port=2)
        with self.assertRaises(ValueError):
            reuse.dispatch(self.trace, self.events)

    def test_dispatch_after_verification_before_reconnect(self):
        self.events[5] = replace(self.events[5], ns=25)
        with self.assertRaises(ValueError):
            reuse.dispatch(self.trace, self.events)

    def test_accept_before_predecessor_verified(self):
        self.events[2] = replace(self.events[2], ns=23)
        with self.assertRaises(ValueError):
            reuse.dispatch(self.trace, self.events)

    def test_dispatch_before_prior_write_completed(self):
        self.events[4] = replace(self.events[4], ns=23)
        with self.assertRaises(ValueError):
            reuse.dispatch(self.trace, self.events)

    def test_unknown_responding_socket(self):
        self.events.append(Event(500, 0, 4, "respond", 0, 0))
        with self.assertRaisesRegex(ValueError, "unexpected responding socket"):
            reuse.dispatch(self.trace, self.events)
