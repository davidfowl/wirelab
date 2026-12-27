"""Mark only the original inside branch as absent in a disposable host."""
from pathlib import Path
import socket
import sys

from comparison.boundary.run import TIMEOUT, receive
from tests.interop import server
from tests.library.consumers import request
from .run import PATH, PORT, SIZE, payload


def check(binary):
    with server([binary, str(PORT), "8", "512", "alternate", str(SIZE)], PORT):
        with socket.create_connection(("127.0.0.1", PORT), TIMEOUT) as peer, peer.makefile("rb") as reader:
            for label in "ABCDB":
                peer.sendall(request(b"GET", f"{PATH}?{label}".encode()))
                if label == "B":
                    receive(reader, 200, payload(SIZE))
                else:
                    receive(reader, 404, b"")
    print("Only B still returned the 64 KiB reply.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("enable assertions")
    check(Path(sys.argv[1]).resolve())
