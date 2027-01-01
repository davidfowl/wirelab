"""Offline tests under unittest. Run the module in tools/netns.py for one real queue."""
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from .sockets import LOOPBACK, recheck, snapshot

HEADER = "sl local_address rem_address st tx_queue rx_queue tr tm->when retrnsmt uid timeout inode\n"


def entry(state, inode, tx=0, rx=0, port=8000):
    return (f"0: {LOOPBACK:08X}:{port:04X} 00000000:0000 {state} {tx:08X}:{rx:08X} "
            f"00:00000000 00000000 0 0 {inode}\n")


class Sockets(TestCase):
    def setUp(self):
        self.proc = Path(self.enterContext(TemporaryDirectory()))
        process = self.proc / "123"
        (process / "fd").mkdir(parents=True)
        for i, target in enumerate(("socket:[71]", "socket:[71]", "socket:[72]", "pipe:[73]")):
            (process / "fd" / str(i)).symlink_to(target)
        (process / "net").mkdir()
        self.table = process / "net/tcp"

    def test_listener_and_orphaned_writes(self):
        self.table.write_text(HEADER + entry("0A", 71, rx=2) + entry("01", 72, tx=128, rx=456) +
                              entry("04", 0, tx=321) + entry("06", 0) + entry("01", 0, tx=55, port=8001))
        self.assertEqual(snapshot(123, 8000, self.proc),
                         dict(sockets=3, queued=2, active=2, pending_bytes=449,
                              listener=dict(port=8000, fd=0, inode=71)))

    def test_socket_that_closes_during_the_walk(self):
        self.table.write_text(HEADER + entry("0A", 71))
        read = Path.readlink

        def closing(path):
            if path.name == "2":
                raise FileNotFoundError(path)
            return read(path)

        with patch.object(Path, "readlink", closing):
            self.assertEqual(snapshot(123, 8000, self.proc)["sockets"], 2)

        def gone(path):
            raise FileNotFoundError(path)

        with patch.object(Path, "readlink", gone), self.assertRaises(ValueError):
            snapshot(123, 8000, self.proc)

    def test_same_descriptor_now_holds_another_socket(self):
        self.table.write_text(HEADER + entry("0A", 71))
        listener = snapshot(123, 8000, self.proc)["listener"]
        fd = self.proc / "123/fd/0"
        fd.unlink()
        fd.symlink_to("socket:[72]")
        with self.assertRaisesRegex(ValueError, "descriptor changed"):
            recheck(123, listener, self.proc)

    def test_incomplete_or_wrong_listener(self):
        listener = entry("0A", 71)
        for text in (HEADER, HEADER + entry("0A", 100), HEADER + listener * 2, listener,
                     HEADER + listener + "0: truncated\n", HEADER + entry("0A", 71, port=8001)):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.table.write_text(text)
                snapshot(123, 8000, self.proc)


def child():
    with socket.create_server(("127.0.0.1", 0)) as listener:
        print(listener.getsockname()[1], flush=True)
        if sys.stdin.buffer.read(1):
            with listener.accept()[0]:
                print("accepted", flush=True)
                sys.stdin.buffer.read(1)


def control():
    with subprocess.Popen([sys.executable, "-B", "-m", __spec__.name, "child"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as origin:
        try:
            port = int(origin.stdout.readline())
            empty = snapshot(origin.pid, port)
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                held = snapshot(origin.pid, port)
                origin.stdin.write(b"a")
                origin.stdin.flush()
                if origin.stdout.readline() != b"accepted\n":
                    raise ValueError("accept failed")
                taken = snapshot(origin.pid, port)
                print(empty, held, taken)
                if (not empty["listener"] == held["listener"] == taken["listener"] or
                        [row["queued"] for row in (empty, held, taken)] != [0, 1, 0] or
                        taken["active"] != 1 or taken["sockets"] != empty["sockets"] + 1):
                    raise ValueError("unexpected accept queue or socket counts")
        finally:
            origin.stdin.close()
        if origin.wait(timeout=2):
            raise ValueError("listener failed to exit")


if __name__ == "__main__":
    child() if sys.argv[1:] == ["child"] else control()
