"""Check both TaskBoard variants with and without allocation probes."""
from contextlib import closing
from pathlib import Path
import sys

from examples.apps.check import board, connection, jobs, request
from ..run import PORT, child, port_lock, ready


def replacement(port):
    path = "/tasks/4"
    with closing(connection(port)) as peer:
        peer.connect()
        original = peer.sock
        _, created, _ = request(peer, "PUT", path, 201, b"old", If_None_Match="*")
        stale = created["ETag"]
        assert stale and request(peer, "GET", path, 200)[2] == b"old"
        request(peer, "GET", path, 304, If_None_Match=stale)

        # Equal lengths make a stale body indistinguishable by length alone.
        _, updated, _ = request(peer, "PUT", path, 204, b"new", If_Match=stale)
        current = updated["ETag"]
        assert current and current != stale
        for _ in range(3):
            for tag, status, expected in ((stale, 200, b"new"), (current, 304, b"")):
                _, fields, data = request(peer, "GET", path, status, If_None_Match=tag)
                assert fields.get_all("ETag") == [current] and data == expected
            _, head, data = request(peer, "HEAD", path, 200)
            assert not data and head["ETag"] == current and head["Content-Length"] == "3"
            assert request(peer, "GET", path, 200)[2] == b"new"
        # HTTPConnection can silently reconnect between requests.
        assert peer.sock is original and original.fileno() >= 0


def check(root):
    if not __debug__:
        raise RuntimeError("enable response assertions")
    for arm in ("stock", "cached"):
        for mode in ("ordinary", "probe"):
            binary = root / f"{arm}-{mode}" / "app/Apps"
            with port_lock(PORT), child([binary, str(PORT), "1024"]) as proc:
                ready(proc)
                board(PORT)
                replacement(PORT)
                jobs(PORT)
                if proc.poll() is not None:
                    raise RuntimeError(f"{binary} exited during checks")
                print(arm, mode, "passed task board, ETag replacement and job monitor", flush=True)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
