"""Exercise the host handoff offline, including a missing or stale driver."""
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import channel, host, proxy


class Host(TestCase):
    def test_archive_selection_precedes_capture(self):
        revision = "a" * 40
        args = ["host", "--records", "records", "--archive", "load.zip", "--nginx", "nginx",
                "--revision", revision, "--language", "dotnet", "--root", "left", "--rate", "100",
                "--control"]
        for probe in (None, "b" * 40):
            extra = ["--probe-revision", probe] if probe else []
            with self.subTest(probe=probe), TemporaryDirectory() as tmp:
                output = Path(tmp) / "result"
                with patch("sys.argv", [*args, "--output", str(output), *extra]), \
                        patch("sys.stderr", new_callable=StringIO) as errors, \
                        patch.object(host.archives, "selected", side_effect=ValueError("wrong app")) as select, \
                        patch.object(host, "capture") as capture:
                    self.assertEqual(host.main(), 2)
                select.assert_called_once_with(Path("records"), Path("load.zip"), revision, "dotnet", "left",
                                               probe_revision=probe)
                self.assertIn("wrong app", errors.getvalue())
                capture.assert_not_called()
                self.assertFalse(output.exists())

    def test_wrong_trial_and_wrong_step(self):
        for kind, digest in (("tail", "b"), ("ready", "a")):
            reader = BytesIO()
            channel.send(reader, kind=kind, plan_sha256=digest)
            reader.seek(0)
            with self.assertRaisesRegex(ValueError, "expected tail"):
                host.receive(reader, "tail", "a")

    def test_truncated_or_oversized(self):
        with patch.object(channel, "MAX_BYTES", 10):
            for raw in (b"", b"{}", b"[]\n", b'{"k":1234}\n'):
                with self.subTest(raw=raw), self.assertRaises(ValueError):
                    channel.read(BytesIO(raw))
            with self.assertRaises(ValueError):
                channel.send(BytesIO(), k=1234)

    def test_changed_clock_reply(self):
        for changes in (dict(send_ns=2), dict(stamp_ns=2)):
            reader = BytesIO()
            channel.send(reader, kind="ping", send_ns=10)
            channel.send(reader, **(dict(kind="exchange", send_ns=10, stamp_ns=20, receive_ns=30) | changes))
            reader.seek(0)
            with patch.object(host, "monotonic_ns", return_value=20), self.assertRaisesRegex(ValueError, "exchange"):
                host.prepare(reader, BytesIO(), None, None, None)


class Proxy(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / "nginx.pid").write_text("90\n")
        self.family = self.enterContext(patch.object(proxy, "processes", return_value=[90, 43, 42]))
        for pid in (90, 42, 43):
            process = self.root / str(pid)
            process.mkdir()
            parent = 1 if pid == 90 else 90
            (process / "stat").write_text(f"{pid} (test) nginx) S {parent} " + "0 " * 9 +
                                          f"{pid + 1} {pid + 2} " + "0 " * 6 + f"{pid + 3}\n")
            (process / "status").write_text("VmHWM:\t256 kB\nVmRSS:\t128 kB\n")
            (process / "cgroup").write_text("0::/\n")

    def sample(self):
        return proxy.snapshot(self.root, self.root, self.root)

    def test_separate_master_and_sorted_worker_counters(self):
        with patch.object(proxy, "monotonic_ns", side_effect=[120, 123]), \
                patch.object(proxy.os, "sysconf", return_value=250) as hz:
            row = self.sample()
        hz.assert_called_once_with("SC_CLK_TCK")
        expected = [dict(pid=i, start_ticks=i + 3, group_inode=self.root.stat().st_ino,
                         user_ticks=i + 1, system_ticks=i + 2, rss_kib=128, hwm_kib=256) for i in (90, 42, 43)]
        self.assertEqual(row, dict(began_ns=120, ended_ns=123, hz=250, processes=expected))

    def test_incomplete_or_changed_worker_set(self):
        for children in ([90, 42], [90, 42, 42], [90, 42, 43, 44]):
            self.family.return_value = children
            with self.subTest(children=children), self.assertRaises(ValueError):
                self.sample()
        self.family.side_effect = [[90, 42, 43], [90, 42, 44]]
        with self.assertRaisesRegex(ValueError, "changed"):
            self.sample()

    def test_wrong_parent(self):
        stat = self.root / "42/stat"
        stat.write_text(stat.read_text().replace("S 90 ", "S 91 "))
        with self.assertRaisesRegex(ValueError, "parent"):
            self.sample()
