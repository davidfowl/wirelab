"""Count first-byte waits in an unmodified native Rattle hello process."""
import argparse
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import socket
import time
from tempfile import TemporaryDirectory

from bench.idle_fin.run import GET, LAST, PER_CONNECTION
from tests.interop import server
from tests.library.consumers import HELLO, response
from tests.library.head_timeline import connection
from tests.library.outcomes import free_port


def check(address, pipeline):
    with socket.create_connection(address, 5) as peer, peer.makefile("rb") as reader:
        port = peer.getsockname()[1]
        if pipeline:
            peer.sendall(GET + GET + LAST)
            for _ in range(3):
                response(reader, 200, HELLO)
        else:
            for index in range(PER_CONNECTION):
                peer.sendall(LAST if index == PER_CONNECTION - 1 else GET)
                response(reader, 200, HELLO)
        assert reader.read(1) == b""
        return port


@contextmanager
def trace(binary, root, clients):
    """Collect one file per worker, including the final send shutdown."""
    data = binary.read_bytes()
    if data != binary.with_suffix(".verdict").read_bytes():
        raise ValueError("hello differs from its native verdict")
    port = free_port()
    command = ["strace", "--kill-on-exit", "-ff", "-ttt", "-T", "-xx", "-s", "16",
               "-o", str(root / "worker"), "-e", "trace=accept,accept4,poll,setsockopt,read,shutdown,close",
               str(binary.resolve()), str(port)]
    with server(command, port) as proc:
        yield ("127.0.0.1", port), sha256(data).hexdigest()
        # A client can see EOF before strace has written the syscall
        # return. Include the readiness connection opened by server().
        deadline = time.monotonic() + 5
        while sum(f.read_bytes().count(b"SHUT_WR) ") for f in root.glob("worker.*")) < clients + 1:
            if time.monotonic() >= deadline:
                raise TimeoutError("missing worker shutdown trace")
            time.sleep(.01)
        proc.kill()  # --kill-on-exit also terminates the traced listener.


def measure(binary):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        with trace(binary, root, clients=2) as (address, digest):
            serial = check(address, False)
            pipeline = check(address, True)
        report = {"sha256": digest}
        for name, client, requests in (("serial", serial, PER_CONNECTION), ("pipeline", pipeline, 3)):
            events = list(connection(root, client))
            counts = Counter(event.name for event in events)
            assert sum(e.value for e in events if e.name == "read") == (requests - 1) * len(GET) + len(LAST)
            report[name] = dict(requests=requests, reads=counts["read"], polls=counts["poll"],
                                receive_timers=counts["armed"], expired_timers=counts["EAGAIN"])
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hello", type=Path, nargs="+")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for path in args.hello:
        print(json.dumps(measure(path)), flush=True)
