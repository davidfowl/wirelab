"""Observe initial fields and trailers separately on HTTP/1.1 loopback streams."""
import io
from itertools import product
import socket

from tests.library.consumers import request


def read_fields(reader):
    fields = {}
    normalized = bytearray()
    while True:
        line = reader.readline()
        assert line.endswith(b"\r\n"), line
        if line == b"\r\n":
            return fields, bytes(normalized) + b"\r\n"
        name, value = line[:-2].split(b":", 1)
        fields.setdefault(name.lower(), []).append(value)
        normalized.extend(name.lower() + b":" + value.strip(b" \t") + b"\r\n")


def values(fields, key):
    return [v.strip(b" \t") for v in fields.get(key, ())]


def read_chunks(reader):
    # The controlled origins use plain hexadecimal sizes. Accept any
    # distribution of the three content bytes across nonempty chunks.
    data = bytearray()
    while True:
        line = reader.readline()
        assert line.endswith(b"\r\n") and line[:-2]
        assert all(c in b"0123456789abcdefABCDEF" for c in line[:-2])
        size = int(line[:-2], 16)
        if size == 0:
            break
        assert size + len(data) <= 3
        data.extend(reader.read(size))
        assert reader.read(2) == b"\r\n"
    trailers, block = read_fields(reader)
    assert list(trailers) == [b"x-note"] and values(trailers, b"x-note") == [b"end"]
    return bytes(data), block


def check_sections(engine, port, timeout, *, library):
    captures = []
    offer = b"TE: trailers\r\nConnection: TE\r\n"
    for fields, (kind, body) in product((offer, b""), ((b"body", b"abc"), (b"empty", b""))):
        batch = request(b"GET", b"/control/tails/" + kind, fields)
        batch += request(b"GET", b"/control/links", b"Connection: close\r\n")
        with socket.create_connection(("127.0.0.1", port), timeout) as sock, sock.makefile("rb") as stream:
            sock.sendall(batch)
            wire = stream.read()
        reader = io.BytesIO(wire)
        assert reader.readline().startswith(b"HTTP/1.1 200 ")
        head, initial = read_fields(reader)
        assert values(head, b"x-note") == [b"start"]
        # Kestrel's HTTP/1.1 handler reports the response API capability.
        # Its fixed-length fallback is a separate absence control.
        capability = values(head, b"x-trailer-api")
        if engine == "Kestrel":
            assert capability in ([b"available"], [b"unavailable"])
        else:
            assert not capability
        # The project opts in per request. The Go, Node and nginx handlers
        # explicitly supply optional metadata even without a TE offer.
        present = bool(fields) if library else capability != [b"unavailable"]
        if present:
            assert values(head, b"transfer-encoding") == [b"chunked"]
            assert values(head, b"trailer") == [b"X-Note"]
            assert b"content-length" not in head
            data, trailers = read_chunks(reader)
            assert data == body
        else:
            assert b"transfer-encoding" not in head and b"trailer" not in head
            assert values(head, b"content-length") == [str(len(body)).encode("ascii")]
            assert reader.read(len(body)) == body
            trailers = b"\r\n"
        boundary = reader.tell()
        assert reader.readline().startswith(b"HTTP/1.1 200 ")
        head, successor = read_fields(reader)
        assert b"x-note" not in head and b"transfer-encoding" not in head
        assert values(head, b"content-length") == [b"3"] and reader.read() == b"abc"
        expected = initial + trailers + b"200 %d\n" % len(body) + body
        expected += successor + b"\r\n200 3\nabc"
        # For a chunked response, also end the stream just before the LF
        # completing the trailer section. A buffered client must publish nothing.
        captures.append((wire, expected, boundary - 1 if present else None))
        print(engine, "offer" if fields else "no offer", kind.decode(),
              "trailer end" if present else "fixed length",
              "and intact successor", flush=True)
    return captures
