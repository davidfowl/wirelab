"""Synthetic controls for worker recovery with an independent GET driver."""
from unittest import TestCase
from unittest.mock import patch

from .overlap import verify


class Overlap(TestCase):
    def setUp(self):
        self.gets, self.windows, self.bodies = [], [], []
        for turn in range(9):
            t = 100 * turn
            self.windows.append(dict(turn=turn, trigger=t, received=t + 2, done=t + 50,
                                     helper_cpu_ns=3, helper_queued_ns=turn))
            spans = [(10, 20), (11, 15), (15, 18), (22, 22), (30, 40), (31, 35)]
            for lane, (start, finish) in enumerate(spans, 1):
                self.bodies.append(dict(turn=turn, lane=lane, start=t + start, finish=t + finish))
            for lane, (start, end) in enumerate([(6, 10), (9, 12), (20, 30), (40, 50), (16, 31)] * 4):
                self.gets.append(dict(period=turn // 3, wave=turn % 3, lane=lane,
                                      scheduled=t + 5, entered=t + start, complete=t + end))

    def check(self):
        return verify(self.gets, self.windows, self.bodies)

    def test_contacts_gaps_and_multiple_overlaps(self):
        # 20..30 touches two endpoints and contains a zero-duration upload.
        # 16..31 crosses several uploads but counts as one overlapping GET.
        self.assertEqual(self.check(), dict(before=36, overlap=72, gap=36, after=36,
                                            trigger_overlap=144, median_timed_ns=10,
                                            median_trigger_ns=30, helper_cpu_ns=27, helper_queued_ns=36))

    def test_missing_record(self):
        for group in (self.gets, self.windows, self.bodies):
            last = group.pop()
            with self.assertRaises(ValueError):
                self.check()
            group.append(last)

    def test_stale_identity_and_impossible_times(self):
        w, b, g = self.windows[1], self.bodies[7], self.gets[20]
        for row, key, value in (
            (w, "turn", 0), (b, "turn", 0), (b, "lane", 1), (g, "lane", 1),
            (w, "trigger", 49), (w, "received", 99), (w, "done", 149),
            (w, "helper_cpu_ns", -1), (w, "helper_queued_ns", -1),
            (self.bodies[6], "start", 99), (b, "start", 109),
            (b, "finish", 110), (b, "finish", 151), (g, "scheduled", 101),
        ):
            with self.subTest(key=key, value=value), patch.dict(row, {key: value}):
                with self.assertRaises(ValueError):
                    self.check()

    def test_checksum_must_precede_successor_dispatch(self):
        from .overlap import correlate

        waves = [dict(initial_ns=10, batch_ns=60) for _ in self.windows]
        servers = [dict(marker=f"/echo?{b['turn']}-{20 + b['lane']}", dispatch=b["finish"])
                   for b in self.bodies]
        attempt = dict(begin_ns=0, end_ns=1000)

        def replay(mode="separate"):
            return correlate(self.gets, self.windows, self.bodies, servers, waves, attempt, mode=mode)

        self.assertEqual(replay()["overlap"], 72)
        for row, key, value in ((servers[0], "dispatch", 19), (servers[0], "dispatch", 51),
                                (waves[0], "batch_ns", 51), (attempt, "end_ns", 849)):
            with self.subTest(key=key, value=value), patch.dict(row, {key: value}):
                with self.assertRaises(ValueError):
                    replay()

        # All six uploads now start before the helper receives its signal.
        for w in self.windows:
            w["released"] = w["received"] - 1
        for b in self.bodies:
            b["start"] = b["turn"] * 100 + 1
        self.assertEqual(replay("late")["overlap"], 144)
        with self.assertRaisesRegex(ValueError, "wrong trigger mode"):
            replay()
        for value in (0, 3):
            with patch.dict(self.windows[0], released=value):
                with self.assertRaisesRegex(ValueError, "early or stale"):
                    replay("late")

        for b, server in zip(self.bodies, servers, strict=True):
            t = b["turn"] * 100
            b.update(paused=t + 1, resumed=t + 50, finish=t + 50)
            server.update(dispatch=t + 50)
        self.assertEqual(replay("held")["overlap"], 180)
        with self.assertRaisesRegex(ValueError, "wrong upload mode"):
            replay("late")
        for key, value in (("paused", 2), ("resumed", 49)):
            with patch.dict(self.bodies[0], {key: value}):
                with self.assertRaisesRegex(ValueError, "last byte"):
                    replay("held")


class Process(TestCase):
    def test_same_bytes_when_holding_last_payload_byte(self):
        from .isolated import prefix

        class Writer:
            def __init__(self):
                self.data = bytearray()

            def write(self, part):
                self.data.extend(part)

        for size in (1, 39_999, 40_000, 40_001, 80_000):
            payload = b"x" * size
            for chunked in (False, True):
                writer = Writer()
                tail = prefix(writer, memoryview(payload), chunked)
                self.assertEqual(writer.data.count(b"x"), size - 1)
                writer.write(tail)
                expected = payload
                if chunked:
                    parts = [payload[i:i+40_000] for i in range(0, size, 40_000)]
                    expected = b"".join(b"%x\r\n%s\r\n" % (len(p), p) for p in parts) + b"0\r\n\r\n"
                self.assertEqual(writer.data, expected)

    def test_missing_driver_packet(self):
        import asyncio
        import socket
        from .isolated import receive

        parent, remote = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with parent, remote:
            parent.setblocking(False)
            remote.close()
            with self.assertRaisesRegex(ValueError, "missing"):
                asyncio.run(receive(parent))

    def test_stale_wave_never_counts_a_reply(self):
        import asyncio
        import socket
        from .isolated import split

        parent, remote = socket.socketpair(type=socket.SOCK_SEQPACKET)
        with parent, remote:
            parent.setblocking(False)
            rows = []
            traffic = split(object, parent, rows, [], [], mode="separate")()
            traffic.window = dict(turn=1)
            remote.send(b'{"turn":0}')
            with self.assertRaisesRegex(ValueError, "stale"):
                asyncio.run(traffic.collect(b"1"))
            self.assertEqual(rows, [])
