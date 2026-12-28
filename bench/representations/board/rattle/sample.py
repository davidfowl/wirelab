"""Check native capacity probes without timing their stderr writes."""
from contextlib import closing
from pathlib import Path
import subprocess
import sys

from examples.apps.check import connection, request
from tests.interop import server

PORT = 18399
PATH = "/tasks/1"
CASES = [(3, 8, False), *((1024, n, False) for n in (0, 1, 2, 8)), (1024, 5, True)]


def exercise(peer, size, gets, mixed, tag, value):
    payload = bytes([value]) * size
    # http.client uses chunked transfer coding for an iterable without a length.
    upload = [payload[:512], payload[512:]] if mixed else payload
    condition = {"If_Match": tag} if tag else {"If_None_Match": "*"}
    _, headers, body = request(peer, "PUT", PATH, 204 if tag else 201, upload, **condition)
    current = headers["ETag"]
    assert not body and current and current != tag and headers.get_all("ETag") == [current]
    for method in ["GET"] * gets + (["HEAD", "HEAD"] if mixed else []):
        _, headers, body = request(peer, method, PATH, 200)
        assert headers.get_all("ETag") == [current]
        assert headers.get_all("Content-Length") == [str(size)]
        assert body == (payload if method == "GET" else b"")
    if mixed:
        _, headers, body = request(peer, "GET", PATH, 304, If_None_Match=current)
        assert not body and headers.get_all("ETag") == [current]
    return current


def sample(out, variant):
    cmd = [out / (variant + "-probe"), str(PORT)]
    with server(cmd, PORT, stderr=subprocess.PIPE) as child, closing(connection(PORT)) as peer:
        peer.connect()
        original = peer.sock
        tag = None
        for value, (size, gets, mixed) in enumerate(CASES, start=65):
            tag = exercise(peer, size, gets, mixed, tag, value)
        assert peer.sock is original and original.fileno() >= 0 and child.poll() is None
    # The complete trace is under 1 KiB. Parse after shutdown to check the final 304 too.
    with child.stderr as log:
        rows = iter(line.decode("ascii").split() for line in log)
        for size, gets, mixed in CASES:
            kind, length, capacity, task_bytes = next(rows)
            assert kind == "store" and int(length) == size <= int(capacity)
            copied = 0
            for _ in range(gets + 2 * mixed):
                event, count, retained, body = next(rows)
                assert (event, count, retained) == ("body", length, capacity)
                assert int(body) == (size if variant == "stock" else 0)
                copied += int(body)
            print(variant, size, gets, 2 * mixed, int(mixed), capacity, task_bytes, copied)
        assert next(rows, None) is None


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable response assertions")
    print("variant size gets heads unchanged retained_capacity sizeof_task total_owned_body_capacity")
    for arm in ("stock", "prepared"):
        sample(Path(sys.argv[1]).resolve(), arm)
