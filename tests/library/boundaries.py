"""Run the two-request example in spec/README.md against a buffered handler."""
import socket
import sys

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response

HEAD = request(b"POST", b"/echo", b"Transfer-Encoding: chunked\r\n")
BODY = b"3\r\na\r\n\r\n0\r\nX-Note:end\r\n\r\n"
NEXT = request(b"GET", b"/", b"Connection: close\r\n")
TIMEOUT = 6


def check(language):
    command, port = EXAMPLES[language]
    address = ("127.0.0.1", port)
    with server(command + [str(port)], port):
        # The same payload and successor must survive every adjacent pair of writes.
        for cut in range(len(BODY) + 1):
            with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
                peer.sendall(HEAD + BODY[:cut])
                peer.sendall(BODY[cut:] + NEXT)
                response(reader, 200, b"a\r\n")
                response(reader, 200, HELLO)
                assert reader.read() == b"", cut

        # Half-close only the sender so the server can report incomplete input.
        for cut in range(len(BODY)):
            with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
                peer.sendall(HEAD + BODY[:cut])
                peer.shutdown(socket.SHUT_WR)
                response(reader, 400, b"")
                assert reader.read() == b"", cut

    print(f"{language}  {len(BODY)+1} splits returned 'a' + CRLF then {HELLO!r}. "
          f"All {len(BODY)} incomplete prefixes returned 400 and closed.")


if __name__ == "__main__":
    for name in sys.argv[1:] or EXAMPLES:
        check(name)
