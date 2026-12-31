"""Replay old → new → old without binding a socket or starting a compiler."""
import asyncio
from collections import deque
from contextlib import suppress
from itertools import count
import signal
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bench.rollout import run


class Replay:
    """One ordinary reply per process, then a final request already in flight."""

    def __init__(self, reports, labels, final, keep_first=False, cut_final=False):
        self.reports = iter(zip(reports, labels, strict=True))
        self.final = final
        self.keep_first = keep_first
        self.cut_final = cut_final
        self.pending = deque()
        self.started = []
        self.reaped = []

    async def start(self, program, port, label, descriptor=None, **options):
        self.started.append((program, label))
        report, reply = next(self.reports)
        self.pending.append(reply)
        child = SimpleNamespace(stdin=self, returncode=None)

        async def communicate():
            child.returncode = 0
            return report.encode(), b""

        def kill():
            child.returncode = -signal.SIGKILL

        async def wait():
            self.reaped.append(child.returncode)
            return child.returncode

        child.kill = kill
        child.wait = wait
        child.communicate = communicate
        return child

    async def connect(self, host, port):
        return self, self

    def close(self):
        pass

    def write(self, data):
        if data.startswith(b"GET /?ready "):
            self.marker = data
        else:
            self.request = data

    async def read(self):
        # The supervisor queues one marker before starting each process.
        assert self.marker.startswith(b"GET /?ready ")
        self.marker = None
        label = self.started[-1][1].encode()
        return b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 8\r\n\r\n" + label + b"?ready0"

    async def readuntil(self, delimiter):
        while self.traffic.running and not self.pending:
            await asyncio.sleep(0)
        label = self.pending.popleft() if self.pending else self.final
        if label is None:
            raise asyncio.IncompleteReadError(b"", None)
        target = self.request.split()[1]
        size = len(self.request.partition(b"\r\n\r\n")[2])
        self.body = (label.encode() * run.LARGE if target == b"/large"
                     else label.encode() + target[1:] + str(size).encode())
        close = b"" if self.keep_first and len(self.started) == 1 else b"Connection: close\r\n"
        return b"HTTP/1.1 200 OK\r\n" + close + b"Content-Length: %d\r\n\r\n" % len(self.body)

    async def readexactly(self, size):
        if self.cut_final and not self.traffic.running:
            raise asyncio.IncompleteReadError(self.body[:-1], size)
        return self.body


class Accounting(unittest.IsolatedAsyncioTestCase):
    async def replay(self, reports=("Drained 1", "Drained 1", "Drained 2"), labels="ono", final="o",
                     *, inherited=False, **options):
        fake = Replay(reports, labels, final, **options)
        fake.traffic = run.Traffic(0)
        # Advance the driver's deadlines without changing the event loop clock.
        clock = SimpleNamespace(monotonic=count().__next__)
        loop = SimpleNamespace(open_connection=fake.connect, create_subprocess_exec=fake.start,
                               sleep=lambda _: asyncio.sleep(0), create_task=asyncio.create_task,
                               gather=asyncio.gather, wait_for=asyncio.wait_for)
        commands = {"o": ["previous"], "n": ["current"]}
        with patch.multiple(run, CLIENTS=1, LARGE=16, Traffic=lambda port: fake.traffic,
                            time=clock, asyncio=loop):
            listener = SimpleNamespace(fileno=lambda: 7) if inherited else None
            result = await run.exercise("Rattle", commands, 2, lambda _: None, 0, listener)
        self.assertEqual(fake.started, [("previous", "o"), ("current", "n"), ("previous", "o")])
        return result

    def test_queued_marker_checks_exactly_one_length_generation_and_eof(self):
        valid = b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: 8\r\n\r\nn?ready0"
        self.assertTrue(run.valid_marker(valid, "n"))
        self.assertFalse(run.valid_marker(valid, "o"))
        for other in (valid + b"x", valid[:-1],
                      valid.replace(b"Content-Length", b"Content-Length: 8\r\nContent-Length"),
                      valid.replace(b"Content-Length", b"Transfer-Encoding: chunked\r\nContent-Length")):
            self.assertFalse(run.valid_marker(other, "n"))

    async def test_rollback_includes_inflight_reply_and_terminal_report(self):
        rows, missed = await self.replay()
        self.assertEqual(missed, [])
        self.assertEqual([row["to"] for row in rows], ["new", "old"])
        self.assertEqual([(r["old_replies"], r["new_replies"]) for r in rows], [(1, 1), (3, 1)])
        self.assertEqual([(r["old_handlers"], r["new_handlers"]) for r in rows], [(1, 0), (3, 1)])
        self.assertEqual(rows[-1]["final_stop_result"], "Drained")

    async def test_inherited_markers_are_counted_separately_from_ordinary_work(self):
        rows, missed = await self.replay(("Drained 2", "Drained 2", "Drained 3"), inherited=True)
        self.assertEqual(missed, [])
        self.assertEqual([row["queued_reply"] for row in rows], ["n", "o"])
        self.assertEqual((rows[-1]["old_replies"], rows[-1]["new_replies"]), (5, 2))
        self.assertEqual(set(rows[0]), set(rows[1]))
        self.assertEqual((rows[-1]["old_handlers"], rows[-1]["new_handlers"]), (5, 2))
        self.assertEqual(rows[-1]["final_stop_result"], "Drained")
        self.assertEqual([row["refused_connections"] for row in rows], [0, 0])
        _, missed = await self.replay(("Drained 1", "Drained 2", "Drained 3"),
                                      labels=[None, "n", "o"], inherited=True)
        self.assertIn("no ordinary reply from the initial process", missed)

    async def test_compensating_old_process_counts_do_not_hide_first_stop(self):
        # Both reports add to the expected three old replies.
        _, missed = await self.replay(("Drained 0", "Drained 1", "Drained 3"))
        self.assertTrue(any("swap 0" in msg and " requests, clients have " in msg for msg in missed), missed)

    async def test_zero_calls_and_zero_replies_is_not_a_working_baseline(self):
        _, missed = await self.replay(("Drained 0", "Drained 1", "Drained 2"), labels=[None, "n", "o"])
        self.assertIn("no ordinary reply from the initial process", missed)

    async def test_terminal_stop_undercount(self):
        _, missed = await self.replay(("Drained 1", "Drained 1", "Drained 1"))
        self.assertTrue(any("at the end" in msg and " requests, clients have " in msg for msg in missed), missed)

    async def test_terminal_timeout_despite_matching_counts(self):
        rows, missed = await self.replay(("Drained 1", "Drained 1", "TimedOut 2"))
        self.assertEqual(rows[-1]["final_stop_result"], "TimedOut")
        self.assertTrue(any("TimedOut" in msg for msg in missed), missed)

    async def test_swapped_reply_label(self):
        rows, missed = await self.replay(labels="nno")
        self.assertTrue(any("answered by n, expected o" in msg for msg in missed), missed)
        self.assertEqual(rows[-1]["wrong_replies"], 1)

    async def test_reused_socket_cannot_change_owner_during_swap(self):
        # Either process can still have buffered replies at this moment.
        _, missed = await self.replay(keep_first=True)
        self.assertTrue(any("connection changed from o to n" in msg for msg in missed), missed)

    async def test_missing_final_reply_after_handler_ran(self):
        rows, missed = await self.replay(cut_final=True)
        self.assertTrue(any("cut off" in msg for msg in missed), missed)
        self.assertEqual((rows[-1]["old_handlers"], rows[-1]["old_replies"]), (3, 2))

    async def test_last_unanswered_attempt_is_counted_once(self):
        # The bind-only driver reports a pre-response EOF with no handler
        # call in the CSV. A client cannot infer whether a retry is safe.
        rows, missed = await self.replay(("Drained 1", "Drained 1", "Drained 1"), final=None)
        self.assertEqual(missed, [])
        self.assertEqual([r["fresh_unanswered"] for r in rows], [0, 1])
        self.assertEqual([r["get_unanswered"] + r["post_unanswered"] for r in rows], [0, 1])

    async def test_refusals_are_a_subset_of_connect_errors(self):
        traffic = run.Traffic(0)
        errors = iter((ConnectionRefusedError(), TimeoutError()))

        async def connect(host, port):
            error = next(errors)
            if isinstance(error, TimeoutError):
                traffic.running = False
            raise error

        with patch.object(run.asyncio, "open_connection", connect):
            await traffic.client(1)
        first, second = {}, {}
        ran = {"o": 0, "n": 0}
        baseline = run.account(first, traffic, ran, None)
        run.account(second, traffic, ran, baseline)
        self.assertEqual((first["connect_errors"], first["refused_connections"]), (2, 1))
        self.assertEqual((second["connect_errors"], second["refused_connections"]), (0, 0))

    async def gap_replay(self, *, signal_marker):
        # Hold a second dial across the last marker until the ordinary
        # clients are joining. Taking the CSV snapshot before gather
        # used to omit that connection even though its reply was counted.
        marker, dialing, finishing = asyncio.Event(), asyncio.Event(), asyncio.Event()
        fake = Replay(("Drained 2", "Drained 2", "Drained 4"), "ono", "o")
        late = Replay([], [], "o")

        class Traffic(run.Traffic):
            async def client(self, seed):
                if seed == 1:
                    await marker.wait()
                    self.late = asyncio.current_task()
                await super().client(seed)

        traffic = fake.traffic = late.traffic = Traffic(0)
        traffic.late = None

        async def ready():
            if len(fake.started) == 3:
                if signal_marker:
                    marker.set()
                await dialing.wait()
            return await Replay.read(fake)

        async def connect(host, port):
            if asyncio.current_task() is traffic.late:
                self.assertTrue(traffic.replacing)
                dialing.set()
                await finishing.wait()
                self.assertFalse(traffic.running)
                return late, late
            return fake, fake

        def gather(*clients):
            finishing.set()
            return asyncio.gather(*clients)

        fake.read = ready
        clock = SimpleNamespace(monotonic=count().__next__)
        loop = SimpleNamespace(open_connection=connect, create_subprocess_exec=fake.start,
                               sleep=lambda _: asyncio.sleep(0), create_task=asyncio.create_task,
                               gather=gather, wait_for=asyncio.wait_for)
        commands = {"o": ["previous"], "n": ["current"]}
        with patch.multiple(run, CLIENTS=2, LARGE=16, Traffic=lambda port: traffic, time=clock, asyncio=loop):
            listener = SimpleNamespace(fileno=lambda: 7)
            schedule = run.exercise("Rattle", commands, 2, lambda _: None, 0, listener)
            # All peers, deadlines and process exits are simulated. Bound
            # scheduler turns so a descheduled runner cannot consume the
            # entire watchdog between two callbacks (CI run 53015635975).
            task = asyncio.create_task(schedule)
            try:
                for _ in range(64):
                    await asyncio.sleep(0)
                    if task.done():
                        return task.result(), traffic
                raise TimeoutError("rollout replay stalled after 64 event-loop turns")
            finally:
                if not task.done():
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
                    if not signal_marker:
                        self.assertEqual(fake.reaped, [-signal.SIGKILL])

    async def test_gap_missing_marker_stops_and_cleans_up(self):
        with self.assertRaisesRegex(TimeoutError, "rollout replay stalled"):
            await self.gap_replay(signal_marker=False)

    async def test_gap_connect_finishes_after_last_marker(self):
        (rows, missed), traffic = await self.gap_replay(signal_marker=True)
        self.assertEqual(missed, [])
        self.assertGreater(traffic.gap_connections, 0)
        self.assertEqual(rows[-1]["gap_connections"], traffic.gap_connections)

    def test_final_recount_includes_the_already_stopped_build(self):
        traffic = run.Traffic(0)
        traffic.replies.update(o=3, n=2)
        problems = run.mismatches({"o": 3, "n": 1}, traffic)
        self.assertEqual(problems, ["n ran 1 requests, clients have 2 replies"])


if __name__ == "__main__":
    unittest.main()
