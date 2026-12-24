"""Compare a complete buffered result with every incomplete response prefix."""
import socket

from tests.client.client_pipeline import EMPTY, peer, process, result
from tests.client.responses import ADDR, DIRECT_CLIENTS, request
from tests.interop import port_lock

# The same name occurs before and after the body. A comma and colon are
# data here. The last occurrence has an empty value.
HEAD = (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nTrailer: X-Note\r\n"
        b"X-Note: start\r\n\r\n")
BODY = b"3\r\nabc\r\n"
ZERO = b"0\r\n"
TAIL = b"x-NOTE:\t end \t\r\nX-Note: a,b:c\r\nX-Note: \t\r\n"
FIELDS = b"transfer-encoding:chunked\r\ntrailer:X-Note\r\nx-note:start\r\n\r\n"
TRAILERS = b"x-note:end\r\nx-note:a,b:c\r\nx-note:\r\n"
NEXT = b"\r\n\r\n204 0\n"


def exchange(listener, cmd, parts, expected=None):
    with process(cmd, ["GET", "GET"], sections=True) as client, peer(listener) as (conn, reader):
        request(reader, "GET", 1)
        request(reader, "GET", 2)
        for part in parts:
            if part:
                conn.sendall(part)
        conn.shutdown(socket.SHUT_WR)
        if expected is None:
            result(client, b"", 1)
        else:
            result(client, expected)


def run():
    wire = HEAD + BODY + ZERO + TAIL + b"\r\n"
    expected = FIELDS + TRAILERS + b"\r\n200 3\nabc" + NEXT
    with port_lock(ADDR[1]), socket.create_server(ADDR) as listener:
        listener.settimeout(8)
        for cmd in DIRECT_CLIENTS:
            # Stop after at least one response byte. A clean EOF before
            # the response begins exercises the separate retry policy.
            for offset in range(1, len(wire)):
                try:
                    exchange(listener, cmd, [wire[:offset]])
                except Exception as error:
                    raise RuntimeError((cmd, "EOF", offset)) from error
            for offset in range(len(wire) + 1):
                try:
                    exchange(listener, cmd, [wire[:offset], wire[offset:] + EMPTY], expected)
                except Exception as error:
                    raise RuntimeError((cmd, "split", offset)) from error
            print(cmd, len(wire) - 1, "strict nonempty prefixes withheld,",
                  len(wire) + 1, "two-write schedules with separate trailers and successor")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for wire assertions")
    run()
