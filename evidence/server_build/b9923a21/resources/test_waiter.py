"""Replay synthetic full-slot observations without starting either server."""
from unittest.mock import patch

from bench.soak.origin import outcomes
from bench.soak.origin.test_limits import SyntheticOrigin
from . import waiter

MS = 1_000_000
SECOND = 1_000 * MS


class Waiter(SyntheticOrigin):
    def setUp(self):
        super().setUp()
        limits = [dict(self.sample(), began_ns=t * MS, ended_ns=(t + 1) * MS) for t in (1, 1600, 1800)]
        identity = {k: limits[0]["identity"][k] for k in ("pid", "start_ticks", "group_inode")}
        idle = dict(listener=dict(port=8000, fd=3, inode=71), fds=51, sockets=2, socket_fds={"3": 71, "4": 72},
                    active=0, queued=0, pending_bytes=0)
        queue = dict(idle, threads=18, syn_recv=0, soft=512, hard=512, backlog=1024, ss_queued=0,
                     ListenDrops=0, ListenOverflows=0, somaxconn=4096, tcp_max_syn_backlog=2048)
        samples = [dict(queue, began_ns=t * MS, ended_ns=(t + 1) * MS) for t in (100, 900, 1700)]
        counts = dict.fromkeys(outcomes.COMMON | {"HandlerTimeout"}, 0)
        self.row = dict(server="C#", delay_control=False, attempt_log="", log_rows=0, heap_limit=96 << 20,
                        fd_limit=512, checked_after=True, drained=True, limits=limits, origin_identity=identity,
                        queues=dict(samples=samples), origin_port=8000, samples=[idle, idle.copy()],
                        connections=64, occupied=64, admitted=64, finished=64, free=32 << 20,
                        outcomes=dict(counts, Completed=66), started_ns=200 * MS, ended_ns=1530 * MS,
                        upload_ns=SECOND - 1, get_head_ns=700 * MS, get_ns=730 * MS, fin_observed_ns=720 * MS,
                        dial_to_get_ns=SECOND - 1, waiter_ns=SECOND - 1)
        waiter.validate(self.row)

    def test_both_deadlines_apply_even_with_a_timely_half_close(self):
        for change in (dict(upload_ns=SECOND, waiter_ns=SECOND), dict(dial_to_get_ns=SECOND)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "deadline"):
                waiter.validate(self.row | change)

    def test_observations_must_match_clocks_and_outcomes(self):
        for change in (dict(waiter_ns=1), dict(dial_to_get_ns=979 * MS), dict(get_head_ns=731 * MS),
                       dict(fin_observed_ns=None), dict(started_ns=10), dict(ended_ns=1700 * MS),
                       dict(delay_control=True), dict(occupied=63), dict(finished=63), dict(free=0),
                       dict(outcomes=dict(self.row["outcomes"], Overloaded=1)), dict(drained=False),
                       dict(checked_after=False), dict(attempt_log="1 GET /echo")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                waiter.validate(self.row | change)

    def test_dedicated_origin_and_limits(self):
        first, middle, last = self.row["limits"]
        for target, change in ((first, dict(processes=2)), (middle["identity"], dict(start_ticks=1)),
                               (last, dict(peak_bytes=(384 << 20) + 1)), (last, dict(hwm_kib=(176 << 10) + 1)),
                               (self.row["queues"]["samples"][1], dict(fds=449)),
                               (self.row["samples"][-1], dict(active=1))):
            with self.subTest(change=change), patch.dict(target, change), self.assertRaises(ValueError):
                waiter.validate(self.row)
        for key in ("soft", "hard"):
            samples = [s | {key: 513} for s in self.row["queues"]["samples"]]
            with self.subTest(key=key), self.assertRaises(ValueError):
                waiter.validate(self.row | dict(queues=dict(samples=samples)))
