from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import sockets


def row(inode, state, port=8080, address="0100007F"):
    return f"0: {address}:{port:04X} 0100007F:1F90 {state} 0:0 0:0 0 0 0 {inode} 1\n"


class Sockets(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(TemporaryDirectory())
        root = Path(tmp)
        self.enterContext(patch.object(sockets, "PROC", root))
        self.fd, self.net = root / "1/fd", root / "1/net"
        self.fd.mkdir(parents=True)
        self.net.mkdir()
        for i, inode in enumerate((11, 12, 13, 14)):
            (self.fd / str(i)).symlink_to(f"socket:[{inode}]")
        (self.fd / "4").symlink_to("pipe:[15]")
        (self.net / "tcp").write_text("header\n" + row(11, "0A") + row(12, "01") +
                                      row(13, "01", 9000) + row(15, "01") + row(16, "01") + row(0, "06"))

    def test_ignore_other_process_client_pipe_and_time_wait(self):
        sockets.check(sockets.sample(1, 8080), 1)

    def test_duplicate_fds_and_closing_peer(self):
        (self.fd / "5").symlink_to("socket:[12]")
        (self.net / "tcp6").write_text("header\n" + row(14, "08", address="0"*24 + "01000000"))
        counts = sockets.sample(1, 8080)
        self.assertEqual(counts, dict(listening=1, established=1, other=1, duplicates=1))
        with self.assertRaises(ValueError):
            sockets.check(counts, 1)

    def test_fd_closed_between_listing_and_readlink(self):
        paths = [*self.fd.iterdir(), self.fd / "vanished"]
        with patch.object(Path, "iterdir", return_value=iter(paths)):
            sockets.check(sockets.sample(1, 8080), 1)

    def test_closed_and_invalid_counts(self):
        (self.fd / "1").unlink()
        counts = sockets.sample(1, 8080)
        sockets.check(counts, 0)
        for bad in ({"listening": 0}, {"established": 1}, {"other": 1},
                    {"duplicates": 1}, {"listening": True}, {"established": 0.0}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sockets.check(counts | bad, 0)
