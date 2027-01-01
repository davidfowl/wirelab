"""Check the origin's pending output across a controller handoff."""
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import download


class PendingDownload(TestCase):
    def setUp(self):
        proc = Path(self.enterContext(TemporaryDirectory()))
        origin = proc / "42"
        for process in (origin, proc / "self"):
            (process / "ns").mkdir(parents=True)
            (process / "ns/net").symlink_to("net:[8]")
        self.stat = origin / "stat"
        self.stat.write_text("42 (test) child) R " + "0 " * 18 + "117\n")
        self.fd = origin / "fd/5"
        self.fd.parent.mkdir()
        self.fd.symlink_to("socket:[75]")
        self.enterContext(patch.object(download, "Path", lambda path: proc / Path(path).relative_to("/proc")))
        recheck = partial(download.sockets.recheck, proc=proc)
        self.enterContext(patch.object(download.sockets, "recheck", recheck))
        self.ss = self.enterContext(patch.object(download.subprocess, "check_output"))
        self.line = "ESTAB 0 320 127.0.0.1:9000 127.0.0.1:7000 ino:75 bytes_acked:80\n"
        self.ss.return_value = self.line

    def test_unfinished_on_both_sides(self):
        before = download.pending(42, 9000)
        after = download.pending(42, 9000)
        self.assertEqual((before["start_ticks"], before["peer_port"], before["fd"]), (117, 7000, 5))
        download.check_pending(before, after, 9000, 401)
        # A nonempty Send-Q can contain the entire remainder.
        for sample in (before, after):
            for change in (dict(send_q=321), dict(bytes_acked=81), dict(send_q=0), dict(bytes_acked=0),
                           dict(send_q=True), dict(ended_ns=0)):
                with self.subTest(change=change), patch.dict(sample, change), self.assertRaises(ValueError):
                    download.check_pending(before, after, 9000, 401)
        for key in ("pid", "start_ticks", "port", "peer_port", "fd", "inode"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                download.check_pending(before, after | {key: before[key] + 1}, 9000, 401)
        with self.assertRaises(ValueError):
            download.check_pending(after, before, 9000, 401)
        with self.assertRaises(ValueError):
            download.check_pending(before, after | dict(bytes_acked=79), 9000, 401)
        del after["bytes_acked"]
        with self.assertRaises(ValueError):
            download.check_pending(before, after, 9000, 401)

    def test_inconclusive_socket_data(self):
        self.ss.return_value = self.line.split("bytes_acked")[0]
        missing = download.pending(42, 9000)
        self.assertIsNone(missing["bytes_acked"])
        with self.assertRaisesRegex(ValueError, "inconclusive"):
            download.check_pending(missing, missing, 9000, 401)
        for line in ("", self.line * 2, self.line.strip() + " bytes_acked:90",
                     self.line.replace("320", "0"), self.line.replace(":80", ":0")):
            self.ss.return_value = line
            with self.subTest(line=line), self.assertRaises(RuntimeError):
                download.pending(42, 9000)

    def test_replaced_socket_or_process_during_ss(self):
        def replace_socket(*args, **kwargs):
            self.fd.unlink()
            self.fd.symlink_to("socket:[76]")
            return self.line

        def replace_process(*args, **kwargs):
            self.stat.write_text(self.stat.read_text().replace("117", "118"))
            return self.line

        for change in (replace_process, replace_socket):
            self.ss.side_effect = change
            with self.subTest(change=change), self.assertRaises(ValueError):
                download.pending(42, 9000)
