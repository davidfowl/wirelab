"""Offline #210 schedules. All timestamps below are synthetic."""
import json
from unittest import TestCase
from unittest.mock import patch

from tests.library.busy_timeline import Event, MS
from . import idle


def sample(count=1, single=False):
    ports = list(range(20000, 20000 + idle.SLOTS))
    displaced = count if single else idle.BURST
    events, waiters = [], []

    def log(t, slot, port, name, value=0, extra=0):
        events.append(Event(t * MS, slot, port, name, value, extra))

    for slot, port in enumerate(ports):
        mark = 220 if slot == idle.SLOTS - 1 else 110
        log(mark - 1, slot, port, "accept")
        log(mark, slot, port, "idle", mark)
    for slot in range(displaced):
        poll = 930 + (slot * 105 if single else 0)
        if single or slot == 0:
            log(poll, -1, 0, "queued")
        port = ports[slot]
        log(poll + 1, slot, port, "candidate", 110, poll)
        log(poll + 2, slot, port, "retire", 110, 110)
        for offset, name in enumerate(("read_cancel", "shutdown", "close", "release"), 3):
            log(poll + offset, slot, port, name)
        if slot < count:
            peer = 30000 + slot
            start = (900 + slot) * MS
            waiters.append(dict(port=peer, start=start, connected=start + 1, sent=start + 2,
                                received=(poll + 10) * MS))
            log(poll + 7, slot, peer, "accept")
            log(poll + 8, slot, peer, "respond")
    trace = dict(start_ns=MS, checked_ns=3000 * MS, end_ns=3100 * MS, ports=ports, early=0,
                 closed=list(range(displaced)), kept=idle.SLOTS - displaced, waiters=waiters)
    return trace, events[::-1]


class Idle(TestCase):
    def test_hold_waiters_and_keep_burst_active(self):
        peers, requests = [], []

        class FakeClient:
            def __init__(self, port):
                self.peer = self
                peers.append(self)
                self.port = len(peers)

            def getsockname(self):
                return "localhost", self.port

            def sendall(self, data):
                requests.append(data)

            def closed(self):
                return bool(requests) and self.port <= len(requests)

            def get(self):
                return None

            def close(self):
                peers.remove(self)

        def complete(pending):
            self.assertEqual(len(peers), idle.SLOTS + len(pending))
            for waiter, _ in pending.values():
                waiter["received"] = idle.monotonic_ns()

        for count in (1, 16):
            requests.clear()
            with patch.object(idle.clients, "Client", FakeClient), patch.object(idle, "sleep"), \
                    patch.object(idle, "replies", complete):
                trace = idle.measure(1, count)
            self.assertEqual(requests, [idle.clients.GET + (b"G" if count > 1 else b"")] * count)
            self.assertEqual(trace["early"], 0)
            self.assertEqual(trace["kept"], idle.SLOTS - count)
            self.assertFalse(peers)

    def test_budgets(self):
        for single in (False, True):
            for count in (1, 16):
                row = json.loads(json.dumps(idle.extract(*sample(count, single))))
                idle.validate(row, count, single)
                self.assertFalse(idle.failed(row))
                self.assertEqual(row["eligible"], idle.SLOTS)
                self.assertEqual(row["displaced"], count if single else 16)
                self.assertEqual(row["polls"], count if single else 1)
                self.assertEqual(row["late"], 6 if single and count == 16 else 0)

    def test_incomplete_initial_pressure(self):
        trace, events = sample(16, True)
        row = idle.extract(trace, events)
        for eligible in (0, idle.SLOTS - 1):
            self.assertTrue(idle.failed(dict(row, eligible=eligible)))
        trace["waiters"][-1]["sent"] = 931 * MS
        row = idle.extract(trace, events)
        idle.validate(row, 16, True)
        self.assertEqual(row["sent_by_poll"], 15)
        self.assertTrue(idle.failed(row))

    def test_exact_target(self):
        trace, events = sample()
        w = trace["waiters"][0]
        for offset in (-1, 0, 1):
            w["received"] = w["start"] + idle.TARGET + offset
            row = idle.extract(trace, events)
            idle.validate(row, 1, False)
            self.assertEqual(idle.failed(row), offset >= 0)

    def test_bad_measurements(self):
        for field, value in (("observed", 111), ("scan", 209), ("poll", 1), ("read_cancel", 0),
                             ("stamp", 1), ("slot", 127), ("release", 950 * MS)):
            row = idle.extract(*sample())
            row["claims"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                idle.validate(row, 1, False)
        with self.assertRaises(ValueError):
            idle.validate(idle.extract(*sample()), 1, True)
        row = idle.extract(*sample(16))
        row["waiters"][1]["slot"] = 0
        with self.assertRaises(ValueError):
            idle.validate(row, 16, False)

    def test_missing_observations(self):
        for removed in ("queued", "release", "candidate", "respond", "accept"):
            trace, events = sample()
            row = idle.extract(trace, [e for e in events if e.name != removed])
            idle.validate(row, 1, False)
            self.assertTrue(idle.failed(row))
        trace, events = sample()
        trace["waiters"][0]["received"] = None
        row = idle.extract(trace, events)
        idle.validate(row, 1, False)
        self.assertTrue(idle.failed(row))

    def test_ready_order_and_partial_reply(self):
        head = b"HTTP/1.1 200 OK\r\nContent-Length: 12\r\n\r\n"

        class Peer:
            def __init__(self, *chunks):
                self.chunks = iter(chunks)

            def recv(self, n):
                return next(self.chunks)

        first, second = Peer(head, idle.clients.HELLO), Peer(head + idle.clients.HELLO)
        a, b = dict(received=None), dict(received=None)
        pending = {first: (a, bytearray()), second: (b, bytearray())}
        ready = [([first, second], [], []), ([first], [], [])]
        with patch.object(idle, "select", side_effect=ready), patch.object(idle, "monotonic_ns", side_effect=range(10)):
            idle.replies(pending)
        self.assertLess(b["received"], a["received"])
        self.assertFalse(pending)
