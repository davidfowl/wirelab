"""Controls for joining steady GETs to native dispatch and reply events."""
from unittest import TestCase
from unittest.mock import patch

from .replay import join

MS = 1_000_000


class Progress(TestCase):
    def setUp(self):
        self.clients, self.servers = [], []
        self.attempt = dict(begin_ns=0, end_ns=3000 * MS)
        for turn in range(9):
            period, wave = divmod(turn, 3)
            base = (10 + 300 * turn) * MS
            for lane in range(28):
                # The extra upload and the tiny bridge finish after the group.
                tiny = 20 if wave % 2 == 0 else 27
                offset = 220 + (lane == tiny) if lane in (20, 27) else lane + 1
                entered = base + offset * MS
                complete = entered + (20 * turn + lane + 1) * MS
                self.servers.append(dict(marker=f"/echo?{turn}-{lane}",
                                         dispatch=entered + 100, sending=entered + 200,
                                         sent=complete + 100 if lane == 0 else entered + 300))
                if lane < 20:
                    self.clients.append(dict(period=period, wave=wave, lane=lane,
                                             scheduled=base + lane, entered=entered,
                                             submitted=entered + 150, header=entered + 400,
                                             complete=complete))
        # Durations 1..60, 61..120, 121..180 ms. The soak uses indices 30 and 59.
        self.samples = [dict(p50_ms=end - 29, p99_ms=end, slowest_ms=end)
                        for end in (60, 120, 180)]

    def replay(self):
        return join(self.clients, self.servers, self.samples, self.attempt)

    def test_log_order_and_write_returns(self):
        # Dispatch can precede the client's write return. The server can
        # timestamp a successful flush after the client verified its reply.
        expected = [s["dispatch"] for i, s in enumerate(self.servers) if i % 28 < 20]
        self.servers.reverse()
        rows = self.replay()
        self.assertEqual([r["dispatch"] for r in rows], expected)
        self.assertEqual(rows[0]["after_return"], 0)
        self.assertEqual(rows[1]["after_return"], 100)

    def test_missing_upload_successor(self):
        self.servers.pop()
        with self.assertRaises(ValueError):
            self.replay()

    def test_identity_and_causality(self):
        c, s = self.clients[0], self.servers[0]
        for row, key, value in (
            (c, "lane", 1), (s, "marker", "/echo?0-1"),
            (s, "marker", "/echo?9-0"), (self.servers[27], "marker", "/echo?0-28"),
            (c, "submitted", c["entered"] - 1), (c, "header", c["complete"] + 1),
            (s, "dispatch", c["entered"] - 1), (s, "sending", s["dispatch"] - 1),
            (s, "sending", c["header"] + 1), (s, "sent", s["sending"] - 1),
            (s, "sent", self.attempt["end_ns"] + 1),
        ):
            with self.subTest(key=key, value=value), patch.dict(row, {key: value}):
                with self.assertRaises(ValueError):
                    self.replay()

    def test_next_wave_started_while_previous_get_pending(self):
        # Lane zero has finished. The task group still owes lane nineteen.
        self.clients[20]["scheduled"] = self.clients[19]["complete"] - 1
        with self.assertRaises(ValueError):
            self.replay()

    def test_period_summary(self):
        for key in self.samples[1]:
            with self.subTest(key=key), patch.dict(self.samples[1], {key: 1}):
                with self.assertRaises(ValueError):
                    self.replay()
