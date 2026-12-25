"""Exercise graceful stop between a selected Upgrade and its acceptance."""
import argparse
from pathlib import Path
import select
import socket
import subprocess

from conformance.run import HOST, TIMEOUT, child, equal, read_exact
from tests.library.consumers import request
from tests.library.early_hints import NEXT
from tests.server.upgrade.blood.run import CHUNKS, GRANT, OFFER, final


def check(host):
    with child([host, "stop"], 0, stdout=subprocess.PIPE, bufsize=0) as proc:
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError("waiting for the graceful listener")
        port = int(proc.stdout.readline(16))
        with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb", buffering=0) as reader:
            framing = b"Transfer-Encoding: chunked\r\nTrailer: X-End\r\nExpect: 100-continue\r\n"
            peer.sendall(request(b"POST", b"/upgrade", OFFER + framing))
            equal(read_exact(reader, len(GRANT)), GRANT, "grant before stop")
            peer.sendall(CHUNKS + NEXT)
            peer.shutdown(socket.SHUT_WR)
            final(reader, 500)
            equal(reader.read(1), b"", "no switch or successor after stop")
        equal(proc.wait(timeout=TIMEOUT), 0, "Blood listener exit")
        equal(proc.stdout.read(), b"drained\n", "listener drained without an owner")
    print("Graceful stop during Upgrade acceptance closed with 500 and drained.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", type=Path)
    check(parser.parse_args().host.resolve())
