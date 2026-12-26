"""Exercise the driver order as well as the recorded counters."""
import unittest
from unittest.mock import patch

from . import measure, replay

HERE = measure.HERE
LIMIT = measure.run.LARGEST
PINS = [(folder / "sha256").read_text().strip() for folder in (HERE.parents[2], HERE.parent)]


class Driver(unittest.IsolatedAsyncioTestCase):
    async def test_successors_before_next_grant_or_body(self):
        events = []

        class Peer:
            def __init__(self, i):
                self.i = i
                self.writer = self

            async def open(self):
                pass

            def write(self, data):
                if data.startswith(b"POST "):
                    events.append(("grant", self.i, b"chunked" in data))
                elif data != b"0\r\n\r\n":
                    events.append(("write", self.i, data))

            async def drain(self):
                pass

            async def head(self):
                return 100, b""

            async def finish(self, status, head, expected):
                events.append(("sum", self.i, expected))

            async def get(self, route, expected):
                if route == b"/free":
                    events.append(("free", int(expected)))
                else:
                    events.append(("echo", self.i, route, expected))

        def bodies(size=LIMIT):
            return [(b"x", 120) if size == 1 else (b"ab", 195)]

        for work in measure.PLAN_BY_WORK:
            with self.subTest(work=work), patch.object(measure, "payloads", bodies):
                events.clear()
                factory, _, _ = measure.scenario(work, 0, "trim", None)
                driver = factory(0, 0)
                driver.rss = lambda: 1
                driver.payload, driver.total = bodies()[0]
                await driver.wave(0, list(map(Peer, range(8))), list(map(Peer, range(8, 28))), Peer(28))
                self.assertEqual(driver.served, 36)
                self.assertEqual(len(driver.small), 20)
                steps = [i for i, e in enumerate(events) if e[0] == "free"]
                self.assertEqual([events[i][1] for i in steps], [LIMIT * n for n in (1, 7, 6, 7, 8)])
                a, b, c, d, e = steps
                chunked = work.startswith("chunks")
                self.assertCountEqual(events[:a], [("grant", i, i == 0 or chunked) for i in range(7)])
                self.assertEqual(events[b+1:c], [("grant", 7, chunked)])

                def expected(i):
                    marker = b"?0-%d" % ((i + 20) % 28)
                    echo = ("echo", i, b"/echo" + marker, marker)
                    if i >= 8:
                        return [echo]
                    body = b"1\r\nx\r\n" if i == 0 else (b"2\r\nab\r\n" if chunked else b"ab")
                    return [("write", i, body), ("sum", i, b"1 120" if i == 0 else b"2 195"), echo]

                for i in [*range(1, 7), *range(8, 28)]:
                    self.assertEqual([event for event in events[a+1:b] if event[1] == i], expected(i))
                first, last = (7, 0) if work.endswith("_tiny") else (0, 7)
                self.assertEqual(events[c+1:d], expected(first))
                self.assertEqual(events[d+1:e], expected(last))
                self.assertEqual(e, len(events) - 1)


class Replay(unittest.TestCase):
    def setUp(self):
        self.series = replay.data(HERE / "first")
        self.attempts, self.samples, self.events = self.series

    def test_retains_growth_misses_and_order(self):
        results = replay.verify(*self.series, *PINS)
        self.assertEqual([r["start"] for r in results if r["cold_miss"]], [0, 5, 6, 7, 9, 10, 11])
        with self.assertRaisesRegex(ValueError, "start order"):
            replay.verify(*self.series, *PINS, reverse=True)
        self.attempts[0]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            replay.verify(*self.series, *PINS)

    def test_credit_and_body(self):
        event = self.events[0]
        for field, value, reason in (("free_3", 6 * LIMIT, "credit sequence"),
                                     ("final_size", 1, "final body"),
                                     ("single_ns", event["pair_ns"], "observation order")):
            with patch.dict(event, {field: value}), self.assertRaisesRegex(ValueError, reason):
                replay.verify(*self.series, *PINS)

    def test_counter_controls(self):
        row = self.samples[6]
        call = next(k for k in row if k.startswith("released_") and row[k])
        for field, reason in ((call, "release count"), ("slots_0", "capacities"),
                              ("refunded_0", "body count")):
            with patch.dict(row, {field: row[field] + 1}), self.assertRaisesRegex(ValueError, reason):
                replay.verify(*self.series, *PINS)

    def test_worker_held_by_tiny_cannot_also_collect_full(self):
        row = dict(self.samples[6])
        # Period sums and individual capacities fit. Worker 0 would need
        # to run a full upload while blocked on a tiny one in every wave.
        for i in range(8):
            tiny, full = (3, 1) if i == 0 else (0, 2 if i == 1 else 3)
            last = int(i in (2, 3, 4))
            values = (tiny + full, tiny + LIMIT * full, 8 * tiny + LIMIT * full, tiny + full, last, last)
            row.update({f"{k}_{i}": v for k, v in zip(measure.counts.FIELDS, values, strict=True)})
        with self.assertRaisesRegex(ValueError, "worker occupancy"):
            replay.counters([row], [])

    def test_full_final_refund_must_account_for_extra_upload(self):
        for row in self.samples[4:6]:
            row["last_7"] -= 1
            row["last_0"] += 1
        with self.assertRaisesRegex(ValueError, "batch slots"):
            replay.verify(*self.series, *PINS)

    def test_only_one_extra_upload_per_wave(self):
        for row in self.samples[9:12]:
            for i, change in enumerate((2, 2, -2, -2)):
                for field in ("collected", "refunded", "bytes", "slots"):
                    row[f"{field}_{i}"] += change * (LIMIT if field in ("bytes", "slots") else 1)
        with self.assertRaisesRegex(ValueError, "extra uploads"):
            replay.verify(*self.series, *PINS)

    def test_plausible_interior_time_is_indistinguishable(self):
        self.events[0]["single_ns"] += 1
        replay.verify(*self.series, *PINS)
