"""Socket controls and mutations of a two-follow-up client trace."""
import errno
import socket
from unittest import TestCase
from unittest.mock import Mock, patch

from tests.library import idle_slots
from tests.library.busy_timeline import MS
from tests.server.admission.before_send import run


class Observation(TestCase):
    def test_open_unread_and_half_closed(self):
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(1.5)

            def observe(expected):
                record = run.peek(client)
                self.assertEqual(record["state"], expected)
                self.assertLessEqual(record["start"], record["end"])
                self.assertEqual(client.gettimeout(), 1.5)

            observe("pending")
            server.sendall(b"x")
            server.shutdown(socket.SHUT_WR)
            observe("data")
            self.assertEqual(client.recv(1), b"x")
            observe("eof")
            # Receiving EOF does not prevent an attempt in the other direction.
            client.sendall(b"GET")
            self.assertEqual(server.recv(3), b"GET")

    def test_reset_is_distinct_from_eof(self):
        peer = Mock(spec=socket.socket)
        peer.gettimeout.return_value = 15
        peer.recv.side_effect = ConnectionResetError(errno.ECONNRESET, "reset")
        record = run.peek(peer)
        self.assertEqual((record["state"], record["errno"]), ("error", errno.ECONNRESET))
        peer.settimeout.assert_called_once_with(15)

    def test_driver_still_sends_after_eof(self):
        trace = {}
        client = Mock()
        client.peer.getsockname.return_value = ("127.0.0.1", 101)
        client.peer.recv.return_value = b""
        client.reply.side_effect = AssertionError(b"")
        with patch.object(idle_slots, "Client", return_value=client), \
             patch.object(idle_slots, "admitted"), patch.object(idle_slots.time, "sleep"):
            with self.assertRaisesRegex(AssertionError, "follow-up 1"):
                idle_slots.busy(0, 1, trace=trace, before_send=run.peek)
        client.peer.sendall.assert_called_once_with(idle_slots.GET)
        event, = run.check_peer(trace["clients"][0], True)
        self.assertEqual((event["number"], event["state"]), (1, "eof"))
        self.assertEqual(trace["first"]["number"], 1)


class Replay(TestCase):
    def setUp(self):
        self.peer = dict(port=101, sends=[0, 4 * MS, 40 * MS], sent=[5 * MS, 41 * MS],
                         replies=[MS, 6 * MS], sleep=[[7 * MS, 37 * MS]],
                         failure=dict(index=0, number=2, failed=42 * MS, error="EOF"),
                         peeks=[dict(start=2 * MS, end=3 * MS, state="pending"),
                                dict(start=38 * MS, end=39 * MS, state="eof")])

    def test_eof_before_failed_send(self):
        event, = run.check_peer(self.peer, True)
        self.assertEqual((event["port"], event["number"], event["send"]), (101, 2, 40 * MS))

    def test_failure_without_prior_eof(self):
        self.peer["peeks"][1]["state"] = "pending"
        self.assertEqual(run.check_peer(self.peer, True), [])

    def test_error_number_matches_state(self):
        sample = self.peer["peeks"][1]
        for state in ("pending", "eof", "data"):
            sample.update(state=state, errno=errno.ECONNRESET)
            with self.subTest(state=state), self.assertRaises(ValueError):
                run.check_peer(self.peer, True)
        sample["state"] = "error"
        event, = run.check_peer(self.peer, True)
        self.assertEqual(event["errno"], errno.ECONNRESET)
        del sample["errno"]
        with self.assertRaises(ValueError):
            run.check_peer(self.peer, True)

    def test_plain_control_excludes_observations(self):
        with self.assertRaises(ValueError):
            run.check_peer(self.peer, False)
        del self.peer["peeks"]
        self.assertEqual(run.check_peer(self.peer, False), [])

    def test_missing_and_extra_samples(self):
        records = self.peer["peeks"]
        for changed in (records[:1], records + records[-1:]):
            with self.subTest(length=len(changed)), self.assertRaises(ValueError):
                run.check_peer(dict(self.peer, peeks=changed), True)

    def test_impossible_order_or_state(self):
        for index, change in [(0, dict(start=MS - 1)), (0, dict(end=4 * MS + 1)),
                              (1, dict(start=37 * MS - 1)), (1, dict(end=38 * MS - 1)),
                              (1, dict(end=40 * MS + 1)), (1, dict(state="unknown")),
                              (0, dict(state="eof"))]:
            records = self.peer["peeks"].copy()
            records[index] = dict(records[index], **change)
            with self.subTest(index=index, change=change), self.assertRaises(ValueError):
                run.check_peer(dict(self.peer, peeks=records), True)
