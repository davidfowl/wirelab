"""Regression controls for the isolated full-listener measurements."""
from collections import Counter
from contextlib import nullcontext
import gzip
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from ... import run
from .replay import HERE, MS, read, replay


def lines(name):
    with gzip.open(HERE / (name + ".jsonl.gz")) as stream:
        return list(stream)


class Clock(unittest.IsolatedAsyncioTestCase):
    async def test_scheduler_pause_after_completion(self):
        now = 1.1

        async def sleep(seconds):
            nonlocal now
            now = 2

        writer = Mock(drain=AsyncMock())
        writer.get_extra_info.return_value = ("127.0.0.1", 1234)
        api = SimpleNamespace(get_running_loop=lambda: SimpleNamespace(time=lambda: now),
                              timeout=lambda _: nullcontext(Mock()), sleep=sleep,
                              open_connection=AsyncMock(return_value=(None, writer)))
        # The old trace sampled again after first success. Let it lose
        # 3 ms there, without moving the actual completion.
        clock = Mock()
        clock.monotonic_ns.side_effect = [1100 * MS] * 5 + [1103 * MS]
        trace = []
        times = {key: [] for key in ("fresh", "reuse", "wire", "dispatch")}
        with patch.object(run, "time", clock), patch.object(run, "asyncio", api), \
                patch.object(run, "receive", AsyncMock(return_value="announced")):
            count, first = await run.client(0, SimpleNamespace(random=lambda: 1), 1, 2,
                                            Counter(), times, [], trace=trace, delay=0)
        self.assertEqual((count, first), (1, 100))
        self.assertEqual(trace[0]["end"], (1000 + first) * MS)


class Network(unittest.TestCase):
    def test_original_and_rejection(self):
        read(lines("original"))
        rejected = lines("rejected")
        with self.assertRaisesRegex(ValueError, "first success disagrees"):
            read(rejected)
        for i in (1, 3, 4):
            replay(json.loads(rejected[i])["trial"])
        with self.assertRaisesRegex(ValueError, "first success disagrees"):
            replay(json.loads(rejected[2])["trial"])

    def test_earlier_success_does_not_clear_a_pending_reply(self):
        rows = read(lines("packets"))[1] + read(lines("review"))[1]
        self.assertEqual(sum(row["result"]["zero"] for row in rows), 0)
        pending = [item for row in rows for item in row["waiting"]]
        self.assertEqual(len(pending), 5)
        self.assertEqual(sum("held" in item for item in pending), 3)
        self.assertEqual(sum("accept" in item for item in pending), 3)
        for item in pending:
            self.assertEqual((item["phase"], item["stage"]), ("fresh", "reply"))
            self.assertLess(item["drained"], item["end"])
            self.assertNotIn("request", item)

    def test_local_drain_does_not_establish_delivery(self):
        rows = read(lines("review"))[1]
        self.assertEqual([r["result"]["misses"] for r in rows],
                         [[], ["delivery order unknown"], ["before due"], []])
        for i, marker in [(2, "drained"), (3, "begin")]:
            trial = json.loads(lines("review")[i])["trial"]
            [miss] = [a for history in trial["attempts"] for a in history if a["result"] == "empty"]
            [decision] = [t for k, p, t in trial["events"] if p == miss["peer"] and k == "evict"]
            if marker == "drained":
                self.assertLess(miss[marker], decision)
            else:
                self.assertLess(decision, miss[marker])

    def test_wrong_queue_or_inadequate_packet_counts(self):
        saved = lines("packets")
        for key, field, value in [("start", "delay_s", 0), ("end", "drops", 1),
                                  ("start", "packets", 0), ("end", "packets", 100)]:
            row = json.loads(saved[1])
            row[key][field] = value
            with self.subTest(key=key, field=field), self.assertRaises(ValueError):
                read([saved[0], json.dumps(row), *saved[2:]])

    def test_wrong_build_or_schedule(self):
        saved = lines("packets")
        with self.assertRaises(ValueError):
            read(saved, native="another build")
        for incomplete in (saved[:-1], [*saved, saved[-1]], [saved[0], saved[2], *saved[1:4]]):
            with self.assertRaises(ValueError):
                read(incomplete)
