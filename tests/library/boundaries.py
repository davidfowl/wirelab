"""Run the two-request example in spec/README.md against a buffered handler."""
import socket
import sys

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response

HEAD = request(b"POST", b"/echo", b"Transfer-Encoding: chunked\r\n")
BODY = b"3\r\na\r\n\r\n0\r\nX-Note:end\r\n\r\n"
NEXT = request(b"GET", b"/", b"Connection: close\r\n")
TIMEOUT = 6
MARKER = "X-Observed-Note"


def note_cases():
    # Explicit expected signals, independent of the recipient's field parser.
    declaration = b"Trailer: X-Note\r\n"
    yield "header only", b"X-Note: end\r\n", b"", False
    yield "announcement only", declaration, b"", False
    yield "value is case sensitive", declaration, b"X-Note: END\r\n", False
    yield "mixed case and whitespace", declaration, b"x-NoTe:\tend \t\r\n", True
    yield "initial value differs", b"X-Note: begin\r\n" + declaration, b"X-Note:end\r\n", True
    yield "trailer value differs", b"X-Note: end\r\n" + declaration, b"X-Note:begin\r\n", False


def check_notes(address):
    # A second echo detects stale fields surviving request reuse.
    successor = request(b"POST", b"/echo", b"Content-Length: 0\r\nConnection: close\r\n")
    for name, headers, trailers, expected in note_cases():
        head = request(b"POST", b"/echo", b"Transfer-Encoding: chunked\r\n" + headers)
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(head + b"0\r\n" + trailers + b"\r\n" + successor)
            seen = response(reader, 200, b"").get_all(MARKER, [])
            assert seen == (["yes"] if expected else []), (name, seen)
            assert MARKER not in response(reader, 200, b""), name
            assert reader.read() == b"", name


def check(language):
    command, port = EXAMPLES[language]
    address = ("127.0.0.1", port)
    with server(command + [str(port)], port):
        check_notes(address)
        # The same payload and successor must survive every adjacent pair of writes.
        for cut in range(len(BODY) + 1):
            with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
                peer.sendall(HEAD + BODY[:cut])
                peer.sendall(BODY[cut:] + NEXT)
                assert response(reader, 200, b"a\r\n").get_all(MARKER) == ["yes"], cut
                response(reader, 200, HELLO)
                assert reader.read() == b"", cut

        # Half-close only the sender so the server can report incomplete input.
        for cut in range(len(BODY)):
            with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
                peer.sendall(HEAD + BODY[:cut])
                peer.shutdown(socket.SHUT_WR)
                assert MARKER not in response(reader, 400, b""), cut
                assert reader.read() == b"", cut

    print(f"{language} passed {len(list(note_cases()))} trailer controls. {len(BODY)+1} splits returned 'a' + CRLF then {HELLO!r}. "
          f"All {len(BODY)} incomplete prefixes returned 400 and closed.")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable assertions")
    for name in sys.argv[1:] or EXAMPLES:
        check(name)
