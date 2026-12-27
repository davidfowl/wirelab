"""Check the same compiled fixtures as the head and body EOF proofs."""
import argparse
from importlib import import_module
from pathlib import Path
import socket

from tests.direct_checks import POST, TE
from tests.interop import server
from tests.server.head_eof_checks import reply
from tests.streaming.stream_checks import response

# Reuse the exact fresh and pipelined cuts, including cuts inside CRLF.
heads = import_module("evidence.check-head-eof")
PORT = 18094


def short_body(reversed_filter):
    # evidence/check-eof.py: wait for Continue, then withhold only the final LF.
    with socket.create_connection(("127.0.0.1", PORT), timeout=6) as peer, peer.makefile("rb") as reader:
        peer.sendall(POST + b"Expect: 100-continue\r\n" + TE)
        response(reader, 100)
        peer.sendall(b"1\r\na\r\n0\r\n\r")
        peer.shutdown(socket.SHUT_WR)
        if not reversed_filter:
            reply(reader, 400)
        if reader.read(1):
            raise ValueError("unexpected bytes after body EOF")


def run(work):
    for name in ("stock", "split", "omit", "branch", "commit", "filter", "resume"):
        dll = work / name / "Direct.dll"
        if name in ("stock", "split"):
            heads.live(dll, name)
        with server(["dotnet", str(dll), "serve"], PORT):
            if name == "omit":
                heads.probe(b"\r\n", 400)  # Missing second Fill turns idle EOF into an error.
            elif name == "branch":
                heads.probe(b"\r\n", 400)
                # A nonempty request line now triggers a second start-line read.
                heads.probe(heads.LINE, None)
            elif name == "resume":
                heads.probe(heads.HEAD, None, prior=1)  # Dropped successor.
            elif name == "commit":
                heads.probe(heads.LINE, 400, prior=1)
                heads.probe(heads.LINE, None, prior=2)  # Only the third request loses its 400.
            else:
                short_body(name == "filter")
        print(name, "matched expected EOF behavior", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    if not __debug__:
        parser.error("response checks require assertions")
    run(parser.parse_args().work.resolve())
