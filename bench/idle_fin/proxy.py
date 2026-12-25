"""Observe one ordinary POST through the comparison Go reverse proxy at idle expiry."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
from pathlib import Path
import time

from tests.interop import server
from tests.library.consumers import HELLO
from tests.library.deadlines import HEADER_SECONDS
from tests.library.outcomes import free_port


def established(port):
    # Compare server-side socket identities after each complete reply.
    address = f"0100007F:{port:04X}"
    rows = (line.split() for line in Path("/proc/net/tcp").read_text().splitlines()[1:])
    [inode] = [r[9] for r in rows if r[1] == address and r[3] == "01"]
    assert inode != "0"
    return inode


def request(port, method, path, body=None):
    # A fresh downstream connection leaves reuse to the upstream pool.
    client = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        client.request(method, path, body)
        reply = client.getresponse()
        return reply.status, reply.read()
    finally:
        client.close()


def trial(proxy, hello, offset):
    row = dict(build=sha256(hello.read_bytes()).hexdigest(), offset_ms=offset)
    backend = free_port()
    try:
        with server([str(hello.resolve()), str(backend)], backend):
            port = free_port()
            command = [str(proxy.resolve()), f"127.0.0.1:{port}", f"127.0.0.1:{backend}"]
            with server(command, port):
                assert request(port, "GET", "/") == (200, HELLO)
                origin = time.monotonic_ns()
                previous = established(backend)
                due = origin + HEADER_SECONDS * 10**9
                time.sleep(max(0, (due + offset * 10**6 - time.monotonic_ns()) / 1e9))
                sent = time.monotonic_ns()
                row["attempt_ms"] = round((sent - due) / 1e6, 3)
                status, body = request(port, "POST", "/echo", b"second")
                row["status"] = status
                if (status, body) != (200, b"second"):
                    raise ValueError("missing complete echo")
                row["reused"] = established(backend) == previous
                if offset < 0 and (sent >= due or not row["reused"]):
                    raise ValueError("missing before-expiry reuse")
    except (OSError, HTTPException, AssertionError, ValueError, RuntimeError) as error:
        row["error"] = repr(error)
    return row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proxy", type=Path)
    parser.add_argument("hello", nargs="+", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    for path in args.hello:
        if path.read_bytes() != path.with_suffix(".verdict").read_bytes():
            parser.error(f"{path} differs from its verdict")
    failed = False
    with ThreadPoolExecutor(max_workers=len(args.hello)) as pool:
        for offset in (-2000, 20, 60, 100):
            trials = [pool.submit(trial, args.proxy, h, offset) for h in args.hello]
            for job in trials:
                result = job.result()
                print(json.dumps(result), flush=True)
                failed |= "error" in result
    raise SystemExit(int(failed))
