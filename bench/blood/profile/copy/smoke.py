"""Require the same pipelined HTTP replies from every benchmark variant."""
import argparse
from pathlib import Path
import socket
import subprocess

from comparison.boundary.run import TIMEOUT, receive
from tests.interop import server
from tests.library.consumers import request

from ..run import marker
from .run import CASES, CASES_TO_RUN, MODES, PATH, PORT, host, store, payload


def check_client(args):
    # Check the last byte of a large reply, beyond the response head.
    # Start from an empty store twice, including a known-good control.
    size = CASES["64 KiB"][0]
    data = payload(size)
    cmd = [args.load, str(PORT), PATH, str(size), "4", "4", "1", "4"]
    for good in (True, False):
        with server(host(args, "store", size, 4), PORT):
            store(PORT, data if good else data[:-1] + b"?")
            with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) as client:
                try:
                    if good:
                        marker(client, "ready")
                        client.stdin.write("go\n")
                        client.stdin.flush()
                        marker(client, "done")
                        result, _ = client.communicate("ack\n", timeout=TIMEOUT)
                        assert client.returncode == 0 and result.startswith("4,")
                    else:
                        _, error = client.communicate(timeout=TIMEOUT)
                        assert client.returncode != 0 and "the body differs" in error
                finally:
                    if client.poll() is None:
                        client.kill()
                        client.wait()
    print("The client accepted the reference body and rejected a changed final byte.")


def check(args):
    get = request(b"GET", PATH.encode())
    last = request(b"GET", PATH.encode(), b"Connection: close\r\n")
    for case in CASES_TO_RUN:
        size, connections, _, _ = CASES[case]
        want = (b"ABCDEFGHIJKLMNOPQRSTUVWXYZ" * (size // 26 + 1))[:size]
        for mode in MODES:
            with server(host(args, mode, size, connections), PORT):
                if mode == "store":
                    store(PORT, want)
                with socket.create_connection(("127.0.0.1", PORT), TIMEOUT) as peer, peer.makefile("rb") as reader:
                    peer.sendall(get + last)
                    receive(reader, 200, want)
                    receive(reader, 200, want)
                    assert reader.read(1) == b"", (case, mode)
    print("All ten configurations returned both pipelined replies and closed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--reply", type=Path, required=True)
    parser.add_argument("--load", type=Path, help="also test the instrumented Go client")
    if not __debug__:
        parser.error("run without -O")
    args = parser.parse_args()
    check(args)
    if args.load:
        check_client(args)
