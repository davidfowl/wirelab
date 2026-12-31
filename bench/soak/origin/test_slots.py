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

    def test_mixed_driver_passes_and_records_the_limits(self):
        async def traffic(instance, seconds):
            instance.small.append(.001)
            instance.completed = [1] * run.STEADY

        settled = dict(free=run.BUDGET, threads=2, sockets=1)
        for name, program in run.SERVERS.items():
            trials = [(False, None), (True, None)]
            if name != "C#":
                trials.append((True, 8))
            for enabled, control in trials:
                with (self.subTest(server=name, enabled=enabled, control=control),
                      patch.object(run, "require_native"),
                      patch.object(run.subprocess, "Popen") as start,
                      patch.object(run, "ask", return_value=b""),
                      patch.object(run, "memory", return_value=3000),
                      patch.object(run, "quiet", return_value=settled),
                      patch.object(run.Traffic, "run", traffic)):
                    child = start.return_value
                    child.communicate.return_value = ("stopped\n", None)
                    child.returncode = 0
                    rows, missed = run.soak(name, 1, 1, Mock(), origin_limits=enabled, control_workers=control)
                    self.assertEqual(missed, [])
                    args = start.call_args.args[0]
                    extra = ["64"] if enabled and name != "C#" else []
                    self.assertEqual(args[:len(program)], program)
                    self.assertEqual(args[len(program) + 1:], [str(control or 64), str(run.BUDGET), *extra])
                    recorded = {k: rows[0][k] for k in ("workers", "connections") if k in rows[0]}
                    expected = settings(name) if enabled else {}
                    if control:
                        expected["workers"] = control
                        self.assertEqual(rows[0]["ceiling_kib"], 3000 + 64 * 1024)
                    self.assertEqual(recorded, expected)

    def test_control_must_reduce_native_workers_in_origin_mode(self):
        for name, enabled, workers in (("C#", True, 8), ("Blood", False, 8),
                                       ("Blood", True, 0), ("Rattle", True, 64)):
            with self.subTest(name=name, workers=workers), self.assertRaisesRegex(ValueError, "fewer workers"):
                run.soak(name, 1, 1, origin_limits=enabled, control_workers=workers)

    def test_mismatched_memory_plan_is_rejected_before_launch(self):
        with (patch.object(run, "WORKERS", 8), patch.object(run.subprocess, "Popen") as start,
              self.assertRaisesRegex(ValueError, "memory plan")):
            run.soak("Blood", 1, 1, origin_limits=True)
        start.assert_not_called()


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


class ClientClock(TestCase):
    def test_only_an_early_half_close_can_isolate_a_delayed_check(self):
        from . import waiter_clock

        # GET checked after 1.05 s, plus the 250 ms quiet interval.
        delayed = dict(delay_control=True, resumed_ns=1_050_000_000, fin_observed_ns=749_999_999,
                       upload_ns=30_000_000, get_head_ns=1_050_000_000,
                       get_ns=1_050_000_000, waiter_ns=1_050_000_000,
                       dial_to_get_ns=1_300_000_000, free=run.BUDGET, admitted=64, finished=64,
                       outcomes={"Completed": 66})
        waiter_clock.verify(delayed)
        self.assertFalse(delayed["deadline_met"])
        for change in (dict(fin_observed_ns=750_000_000), dict(upload_ns=1_000_000_000),
                       dict(fin_observed_ns=None), dict(delay_control=False), dict(get_head_ns=900_000_000),
                       dict(outcomes={"Completed": 66, "Rejected": 1})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                waiter_clock.verify(delayed | change)

    def test_half_close_does_not_consume_the_reply(self):
        import select
        import socket
        from . import waiter_clock

        if not hasattr(select, "POLLRDHUP"):
            self.skipTest("requires Linux POLLRDHUP")
        peer, client = socket.socketpair()
        with peer, client:
            peer.sendall(b"ok")
            peer.shutdown(socket.SHUT_WR)
            self.assertIsNotNone(waiter_clock.half_close(client.dup(), 0))
            self.assertEqual(client.recv(2), b"ok")
            self.assertEqual(client.recv(1), b"")
