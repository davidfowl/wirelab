"""Recheck a synthetic C# listener and workload without a server or sockets."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ..test_sockets import HEADER, entry
from . import queueing

LISTENER = dict(port=8000, fd=0, inode=71)
SS = "LISTEN 0 1024 127.0.0.1:8000 0.0.0.0:* uid:1000 ino:71 sk:11\n"


class Queueing(TestCase):
    def setUp(self):
        self.proc = Path(self.enterContext(TemporaryDirectory()))
        for path in ("123/fd", "123/net", "123/ns", "self/ns", "sys/net/core", "sys/net/ipv4"):
            (self.proc / path).mkdir(parents=True)
        for process in ("123", "self"):
            (self.proc / process / "ns/net").symlink_to("net:[9]")
        process = self.proc / "123"
        (process / "fd/0").symlink_to("socket:[71]")
        (process / "fd/1").symlink_to("pipe:[51]")
        (process / "status").write_text("Threads:\t11\n")
        (process / "limits").write_text("Max open files   512    512    files\n")
        (process / "net/netstat").write_text(
            "TcpExt: ListenOverflows Other ListenDrops\nTcpExt: 7 0 12\n")
        (process / "net/tcp").write_text(HEADER + entry("0A", 71, rx=0) +
                                          entry("03", 0) + entry("03", 0, port=8001))
        (self.proc / "sys/net/core/somaxconn").write_text("4096\n")
        (self.proc / "sys/net/ipv4/tcp_max_syn_backlog").write_text("2048\n")
        self.ss = self.enterContext(patch.object(queueing.subprocess, "check_output", return_value=SS))
        self.clock = self.enterContext(patch.object(queueing, "monotonic_ns"))
        self.clock.side_effect = (1, 2, 500_000_000, 1_000_000_001, 1_100_000_000, 1_500_000_000)
        self.rows = [queueing.reading(123, 8000, self.proc, check_backlog=edge) for edge in (True, False, True)]
        self.rows[1].update(queued=56, sockets=65, fds=448)

    def test_transient_descriptor_loss_keeps_the_original_start(self):
        snapshot = queueing.sockets.snapshot(123, 8000, self.proc)
        lost = FileNotFoundError(2, "closed", str(self.proc / "123/fd/57"))
        self.clock.side_effect = (1, 2, 3, 4, 5)
        with patch.object(queueing.sockets, "snapshot", side_effect=[lost, lost, lost, snapshot]):
            row = queueing.reading(123, 8000, self.proc)
        self.assertEqual((row["began_ns"], row["ended_ns"], row["fd_retries"]), (1, 5, 3))

    def test_incomplete_walk_never_extends_the_gap_or_hides_a_lost_process(self):
        for missing in ("fd/57", "net/tcp"):
            failure = FileNotFoundError(2, "missing", str(self.proc / "123" / missing))
            self.clock.side_effect = (1, 1_000_000_001) if missing == "fd/57" else (1,)
            with self.subTest(missing=missing), patch.object(queueing.sockets, "snapshot", side_effect=failure), \
                    self.assertRaises(FileNotFoundError):
                queueing.reading(123, 8000, self.proc)

    def test_limits_and_peak_at_the_boundary(self):
        self.assertEqual(self.ss.call_count, 2)
        result = queueing.score(self.rows, LISTENER)
        self.assertEqual(result["misses"], [])
        self.assertEqual(result["peaks"], dict(queued=56, sockets=65, fds=448, syn_recv=1, threads=11))
        self.assertEqual(result["max_gap_ns"], 1_000_000_000)
        self.assertEqual(result["increases"], dict(ListenDrops=0, ListenOverflows=0))
        self.assertEqual(result["limits"]["tcp_max_syn_backlog"], 2048)

    def test_one_over_the_budget_or_failed_recovery(self):
        for index, key, value in ((1, "queued", 57), (1, "sockets", 66), (1, "fds", 449),
                                  (2, "sockets", 2), (0, "queued", 1), (2, "ss_queued", 1),
                                  (2, "ListenDrops", 13), (2, "ListenOverflows", 8)):
            with self.subTest(key=key), patch.dict(self.rows[index], {key: value}):
                self.assertTrue(queueing.score(self.rows, LISTENER)["misses"])
        for key in ("soft", "hard", "somaxconn", "backlog"):
            rows = [row | {key: 511} for row in self.rows]
            self.assertTrue(queueing.score(rows, LISTENER)["misses"])

    def test_reject_incomplete_or_inconsistent_observations(self):
        for key, value in (("ended_ns", 1_000_000_002), ("began_ns", 1), ("ListenDrops", 11),
                           ("threads", False), ("listener", dict(LISTENER, inode=75)), ("soft", 511)):
            with self.subTest(key=key), patch.dict(self.rows[1], {key: value}), self.assertRaises(ValueError):
                queueing.score(self.rows, LISTENER)
        with self.assertRaises(ValueError):
            queueing.score(self.rows[:1], LISTENER)
        self.ss.return_value = SS.replace("ino:71", "ino:72")
        with self.assertRaises(ValueError):
            queueing.backlog(LISTENER)
