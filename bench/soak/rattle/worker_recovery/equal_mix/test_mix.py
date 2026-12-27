"""Exercise the real request writer independently of loopback and timing."""
import asyncio
from collections import Counter
from unittest import TestCase
from unittest.mock import patch

from . import capture
from .capture import Equal, counts, run
from .replay import active, bounded, extra, quiet


class Sink:
    def __init__(self):
        self.size = 0

    def write(self, data):
        self.size += len(data)

    async def drain(self):
        pass


class Client(run.Peer):
    def __init__(self):
        super().__init__(0)
        self.parts = Counter()
        self.calls = []

    async def open(self):
        if self.writer is None:
            self.writer = Sink()

    async def head(self):
        return 100, b""

    async def finish(self, status, head, wanted):
        # Simulate the expected end only in the counting fixture.
        if self.last:
            self.writer = None

    async def get(self, target, wanted):
        writer = self.writer
        start = writer.size
        await super().get(target, wanted)
        self.calls.append(target)
        if len(self.calls) > 2:
            self.parts["echo" if target.startswith(b"/echo") else "download"] += writer.size-start

    async def upload(self, data, total, chunked):
        writer = self.writer
        start = writer.size
        await super().upload(data, total, chunked)
        self.calls.append((len(data), chunked))
        self.parts["upload"] += writer.size-start


def traffic():
    group = Equal(0, 0)
    group.released = asyncio.Event()
    group.permits = asyncio.Semaphore(4)
    return group


class Mix(TestCase):
    def cycles(self, index, calls):
        self.assertEqual(len(calls), 100)
        for cycle in range(5):
            parts = calls[cycle*20:(cycle+1)*20]
            # Undo the per-client rotation so a uniform framing
            # substitution cannot disappear in aggregate totals.
            ordered = parts[-index:] + parts[:-index]
            self.assertEqual(ordered[14:17], [b"/bytes/0", b"/bytes/16385", b"/bytes/1000000"])
            chunked = bool((index + cycle) % 2)
            self.assertEqual(ordered[17:], [(n, chunked) for n in (1, 65536, 300000)])

    def test_counts_and_written_bytes(self):
        async def measure():
            group = traffic()
            peers = [Client() for _ in range(20)]
            tasks = [asyncio.create_task(group.client(peer, i)) for i, peer in enumerate(peers)]
            await asyncio.sleep(0)
            self.assertEqual([len(p.calls) for p in peers], [2]*20)
            group.released.set()
            await asyncio.gather(*tasks)
            self.assertEqual(group.completed, [102]*20)
            self.assertEqual(len(group.small), 1420)
            return peers

        peers = asyncio.run(measure())
        posts, downloads = Counter(), Counter()
        for i, peer in enumerate(peers):
            self.assertEqual(peer.calls[:2], [b"/echo?%d" % i, b"/bytes/1000000"])
            self.cycles(i, peer.calls[2:])
            for serial, request in enumerate(peer.calls[2:], 2):
                if isinstance(request, tuple):
                    posts[request] += 1
                elif request.startswith(b"/bytes/"):
                    downloads[request] += 1
                else:
                    self.assertEqual(request, b"/echo?%d-%d" % (i, serial))
        self.assertEqual(posts, {(n, c): 50 for n in (1, 65536, 300000) for c in (False, True)})
        self.assertEqual(downloads, {b"/bytes/%d" % n: 100 for n in (0, 16385, 1000000)})
        self.assertEqual(extra(), tuple(sum(p.parts[k] for p in peers)
                                        for k in ("echo", "download", "upload")))
        self.assertEqual(active("equal"), 70201449)

        # Keep all sizes and framing counts unchanged while giving
        # each client just one kind of upload.
        altered = Counter()
        for i, peer in enumerate(peers):
            calls = [(x[0], bool(i % 2)) if isinstance(x, tuple) else x for x in peer.calls[2:]]
            altered.update(x for x in calls if isinstance(x, tuple))
            with self.assertRaises(AssertionError):
                self.cycles(i, calls)
        self.assertEqual(altered, posts)

    def test_first_get_includes_connect(self):
        class Late(Client):
            now = 0

            async def open(self):
                if self.writer is None:
                    self.now += 2.1
                await super().open()

        peer, group = Late(), traffic()
        group.released.set()
        with patch.object(capture, "time") as clock:
            clock.monotonic.side_effect = lambda: peer.now
            asyncio.run(group.client(peer, 2))
        self.assertEqual(group.small, [2.1] + [0]*68 + [2.1, 0])

    def test_replaced_socket(self):
        class Drop(Client):
            async def get(self, target, wanted):
                await super().get(target, wanted)
                self.writer = Sink()
        with self.assertRaisesRegex(ValueError, "connection replaced"):
            asyncio.run(traffic().client(Drop(), 0))

    def test_equal_total_unequal_progress(self):
        row = dict(served=2048, refused=8, steady_min=102, steady_max=102, cut=0, reset=0, errors=0)
        counts("fixed", row)
        for change in (dict(steady_min=101, steady_max=103), dict(served=2047),
                       dict(refused=7), dict(reset=1), dict(cut=1), dict(errors=1)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "equal work"):
                counts("fixed", row | change)

    def test_sleep_bound(self):
        plan = active("equal")
        points = [(plan + 50*n, plan, 50) for n in (1, 7, 17, 18)]
        self.assertEqual(quiet.polls(*points[-1]), 18)
        bounded(points[:-1])
        with self.assertRaisesRegex(ValueError, "seventeen"):
            bounded(points)

    def test_poll_ambiguity(self):
        # An exact extra probe width cannot be distinguished by rchar alone.
        plan = active("equal") + quiet.wire(None, ["/settle"])
        total = plan + 6*quiet.PROBE
        self.assertEqual(quiet.polls(total, plan, quiet.PROBE), 6)
        self.assertEqual(quiet.polls(total + 50, plan, quiet.PROBE), 7)
        with self.assertRaisesRegex(ValueError, "unaccounted"):
            quiet.polls(total + 1, plan, quiet.PROBE)
