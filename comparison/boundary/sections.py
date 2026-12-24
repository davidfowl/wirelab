"""Observe initial fields and trailers separately on HTTP/1.1 loopback streams."""
import io
from itertools import product
import socket

from tests.library.consumers import request

OFFER = b"TE: trailers\r\nConnection: TE\r\n"
FOLLOW = request(b"GET", b"/control/links", b"Connection: close\r\n")


def read_fields(reader, *, names=None):
    fields = {}
    normalized = bytearray()
    while True:
        line = reader.readline()
        assert line.endswith(b"\r\n"), line
        if line == b"\r\n":
            return fields, bytes(normalized) + b"\r\n"
        name, value = line[:-2].split(b":", 1)
        if names is not None:
            names.append(name)
        fields.setdefault(name.lower(), []).append(value)
        normalized.extend(name.lower() + b":" + value.strip(b" \t") + b"\r\n")


def values(fields, key):
    return [v.strip(b" \t") for v in fields.get(key, ())]


def read_chunks(reader, *, names=None):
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
    trailers, block = read_fields(reader, names=names)
    return bytes(data), trailers, block


def exchange(port, timeout, batch):
    with socket.create_connection(("127.0.0.1", port), timeout) as sock, sock.makefile("rb") as stream:
        sock.sendall(batch)
        return stream.read()


def read_note(reader, engine, body, present):
    assert reader.readline().startswith(b"HTTP/1.1 200 ")
    head, initial = read_fields(reader)
    assert values(head, b"x-note") == [b"start"]
    if engine == "Kestrel":
        assert values(head, b"x-trailer-api") == [b"unavailable"]
    else:
        assert not values(head, b"x-trailer-api")
    if present:
        assert values(head, b"transfer-encoding") == [b"chunked"]
        assert values(head, b"trailer") == [b"X-Note"]
        assert b"content-length" not in head
        data, fields, trailers = read_chunks(reader)
        assert list(fields) == [b"x-note"] and values(fields, b"x-note") == [b"end"]
        assert data == body
    else:
        assert b"transfer-encoding" not in head and b"trailer" not in head
        assert values(head, b"content-length") == [str(len(body)).encode("ascii")]
        assert reader.read(len(body)) == body
        trailers = b"\r\n"
    return initial + trailers + b"200 %d\n" % len(body) + body


def read_successor(reader):
    assert reader.readline().startswith(b"HTTP/1.1 200 ")
    head, successor = read_fields(reader)
    assert head.keys().isdisjoint((b"x-note", b"x-zone", b"trailer", b"transfer-encoding"))
    assert values(head, b"content-length") == [b"3"] and reader.read() == b"abc"
    return successor + b"\r\n200 3\nabc"


def check_declarations(engine, port, timeout, library):
    batch = request(b"GET", b"/control/tails/names", OFFER) + FOLLOW
    wire = exchange(port, timeout, batch)
    reader = io.BytesIO(wire)
    assert reader.readline().startswith(b"HTTP/1.1 200 ")
    head, initial = read_fields(reader)
    assert head.keys().isdisjoint((b"x-note", b"x-zone"))
    lines = values(head, b"trailer")
    names = []
    if engine == "Kestrel":
        assert values(head, b"x-trailer-api") == [b"unavailable"]
        assert not lines and b"transfer-encoding" not in head
        assert values(head, b"content-length") == [b"3"] and reader.read(3) == b"abc"
        block, cut = b"\r\n", None
    else:
        assert values(head, b"transfer-encoding") == [b"chunked"] and b"content-length" not in head
        # The fixtures choose different representations of the same list.
        assert lines == ([b"X-Zone, X-Note"] if library else [b"X-Zone", b"X-Note"])
        declared = [part.strip(b" \t").lower() for line in lines for part in line.split(b",")]
        assert declared == [b"x-zone", b"x-note"]
        data, fields, block = read_chunks(reader, names=names)
        assert data == b"abc" and set(declared) == fields.keys()
        # RFC 9110 §5.3 constrains order within a name. The comma in
        # X-Note is opaque. Cross-name order below describes this fixture.
        assert values(fields, b"x-zone") == [b"west", b"east"]
        assert values(fields, b"x-note") == [b"red, blue"]
        assert names == ([b"X-Note", b"X-Zone", b"X-Zone"] if engine == "Go"
                         else [b"X-Zone", b"X-Note", b"x-zone"])
        cut = reader.tell() - 1
    expected = initial + block + b"200 3\nabc" + read_successor(reader)
    print(engine, "declarations", lines, "trailer order", names, flush=True)
    return wire, expected, cut


def check_sections(engine, port, timeout, *, library):
    captures = []
    for fields, (kind, body) in product((OFFER, b""), ((b"body", b"abc"), (b"empty", b""))):
        batch = request(b"GET", b"/control/tails/" + kind, fields)
        batch += FOLLOW
        wire = exchange(port, timeout, batch)
        reader = io.BytesIO(wire)
        present = bool(fields) if library else engine != "Kestrel"
        expected = read_note(reader, engine, body, present)
        boundary = reader.tell()
        expected += read_successor(reader)
        # For a chunked response, also end the stream just before the LF
        # completing the trailer section. A buffered client must publish nothing.
        captures.append((wire, expected, boundary - 1 if present else None))
        print(engine, "offer" if fields else "no offer", kind.decode(),
              "trailer end" if present else "fixed length",
              "and intact successor", flush=True)
    captures.append(check_declarations(engine, port, timeout, library))
    return captures


def check_offers(engine, port, timeout, cases, policy):
    """Replay only the origin-facing hop, including both changes of offer."""
    captures = []
    for (mode, pair), notes in sorted(cases.items()):
        if mode != policy:
            continue
        batch = request(b"GET", b"/control/tails/body", OFFER if pair[0] else b"")
        batch += request(b"GET", b"/control/tails/empty",
                         (OFFER if pair[1] else b"") + b"Connection: close\r\n")
        try:
            wire = exchange(port, timeout, batch)
            reader = io.BytesIO(wire)
            expected = read_note(reader, engine, b"abc", notes[0])
            boundary = reader.tell()
            expected += read_note(reader, engine, b"", notes[1])
            assert reader.read() == b""
            captures.append((wire, expected, boundary - 1 if notes[0] else None))
        except Exception as error:
            raise RuntimeError((engine, pair, notes)) from error
    assert len(captures) == 4
    print(engine, "passed all four TLC offer pairs with policy", policy, flush=True)
    return captures
