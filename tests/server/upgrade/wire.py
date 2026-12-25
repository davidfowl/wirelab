"""Wire expectations shared by the native upload/Upgrade loopback hosts."""
import select

from conformance.run import TIMEOUT, equal, line, read_exact
from tests.library.early_hints import NEXT, QUIET_SECONDS, check_date

OFFER = b"Connection: Upgrade\r\nUpgrade: ChAt/Ab\r\n"
GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"
SWITCH = b"HTTP/1.1 101 Switching Protocols\r\nConnection: Upgrade\r\nUpgrade: chat/Ab\r\n\r\n"
OPAQUE = NEXT + b"\x00\xff"
FIRST = b"1\r\na\r\n"
CHUNKS = FIRST + b"2\r\nbc\r\n0\r\nX-End: yes\r\n\r\n"


def final(reader, status, reason=b""):
    equal(line(reader), b"HTTP/1.1 %d " % status + reason, "HTTP response")
    check_date(reader)
    if status != 403:
        equal(line(reader), b"Connection: close", "closing")
    if status != 204:
        equal(line(reader), b"Content-Length: 0", "empty body")
    equal(line(reader), b"", "end of fields")


def hold_trailer(peer, reader, control):
    peer.sendall(FIRST)
    if control is not None:
        # Require streaming progress before the second chunk becomes available.
        if not select.select([control], [], [], TIMEOUT)[0]:
            raise TimeoutError("waiting for first decoded byte")
        equal(control.readline(16), b"first\n", "first byte before drain")
    # A complete trailer field without the final blank line cannot transfer ownership.
    peer.sendall(CHUNKS[len(FIRST):-2])
    equal(select.select([peer], [], [], QUIET_SECONDS)[0], [], "waiting for the trailer terminator")
    peer.sendall(b"\r\n")
    equal(read_exact(reader, len(SWITCH)), SWITCH, "switch before first opaque byte")
    peer.sendall(OPAQUE)
