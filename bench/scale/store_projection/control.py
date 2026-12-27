"""A normal GET cannot identify a missing conditional HTTP field."""
from pathlib import Path
import socket
import sys

from comparison.boundary.run import (TIMEOUT, check_bodyless, check_links, check_pipeline,
                                     check_replacement, read_head, receive, request, server)
from .run import MODES, origin, store

KEY = b"/stored-body"
BODY = b"abc"
CASES = (b"", b"If-None-Match: *\r\n", b"iF-noNE-mATch: \t* \r\n",
         b'If-None-Match: "other"\r\n', b"X-If-None-Match: *\r\n")


def exchange(port, verb, fields, status):
    with socket.create_connection(("127.0.0.1", port), TIMEOUT) as peer, peer.makefile("rb") as f:
        peer.sendall(request(verb, KEY, fields) + request(b"GET", KEY, b"Connection: close\r\n"))
        if verb == b"HEAD" or status == 304:
            headers = read_head(f, status)
            assert not headers.get_all("Transfer-Encoding")
            assert headers.get_all("Content-Length", []) in ([], ["3"])
        else:
            receive(f, status, BODY)
        receive(f, 200, BODY)
        assert f.read(1) == b""


def check(root):
    for mode in MODES:
        cmd, port, _ = origin(root, mode, None, None)
        with server(cmd, port):
            check_pipeline(mode, port)
            check_replacement(mode, port)
            check_links("C#", port)
            if mode != "neighbor":
                check_bodyless(mode, port)
            store(port, BODY)
            for verb in (b"GET", b"HEAD"):
                observed = []
                for i, fields in enumerate(CASES):
                    matched = mode != "neighbor" and i in (1, 2)
                    status = 304 if matched else 200
                    exchange(port, verb, fields, status)
                    observed.append(status)
                print(mode, verb.decode(), *observed)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("enable assertions")
    check(Path(sys.argv[1]).resolve())
