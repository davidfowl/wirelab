"""Keep the origin profile separate from the nightly adapter defaults."""
import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from bench.soak import run
from . import admission, settings, slots


class Arguments(TestCase):
    def test_old_invocations_and_independent_limits(self):
        for name, program in run.SERVERS.items():
            with self.subTest(server=name):
                self.assertEqual(admission.command(name, 1234, 8, 4096), [*program, "1234", "8", "4096"])
                tail = ["9", "4096"] if name == "C#" else ["8", "4096", "9"]
                self.assertEqual(admission.command(name, 1234, 8, 4096, 9), [*program, "1234", *tail])
                self.assertEqual(settings(name), dict(connections=64, workers=None if name == "C#" else 64))


class Waiter(IsolatedAsyncioTestCase):
    async def test_early_data_or_eof_fails_before_any_release(self):
        for data in (b"H", b""):
            holder, waiter = run.Peer(None), run.Peer(None)
            waiter.writer = Mock(drain=AsyncMock())
            waiter.reader = asyncio.StreamReader()
            waiter.reader.feed_data(data)
            waiter.reader.feed_eof()
            row = {}
            with self.subTest(data=data), patch.object(admission, "begin", AsyncMock()), \
                    patch.object(run, "Peer", side_effect=[holder, waiter]), \
                    self.assertRaisesRegex(ValueError, "data or EOF"):
                await slots.check(None, 1, 1, row)
            self.assertEqual(row["finished"], 0)


class Deadline(TestCase):
    def test_miss_is_scored_after_drain(self):
        from contextlib import contextmanager
        drained = []

        @contextmanager
        def origin(*args, **kwargs):
            yield None, None
            drained.append(True)

        async def completed(port, occupied, limit, row):
            row.update(free=run.BUDGET, waiter_ns=combined, dial_to_get_ns=total)

        second = 1_000_000_000
        for combined, total in ((second, second - 1), (second - 1, second)):
            drained.clear()
            with self.subTest(combined=combined), patch.object(admission, "origin_server", origin), \
                    patch.object(slots, "check", completed), patch("builtins.print"), \
                    self.assertRaisesRegex(ValueError, "deadline"):
                slots.exercise("C#", 8, 8)
            self.assertEqual(drained, [True])
