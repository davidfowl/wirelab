"""Feed actual response streams to the three pipelined client programs on loopback."""
from pathlib import Path
import socket

from tests.client.client_pipeline import process, peer, result
from tests.client.responses import ADDR, request
from tests.interop import port_lock

ROOT = Path(__file__).resolve().parents[2]
CLIENTS = {
    "C#": ["dotnet", str(ROOT / "src/csharp/bin/Release/net11.0/Direct.dll")],
    "Blood": [str(ROOT / "src/blood/wire")],
    "Rattle": [str(ROOT / "src/rattle/bazel-bin/wire")],
}
METHODS = ["HEAD", "GET", "GET", "GET"]


def schedules(wire, data, body_start, reset):
    yield [wire]
    # Exercise each interior cut of the observed five-byte terminal chunk
    # and both edges. Distinct writes may be coalesced by TCP.
    if len(data) == 10 and reset == "chunked":
        for offset in range(body_start, body_start + 6):
            yield [wire[:offset], wire[offset:]]


def replay(engine, captures, timeout):
    # Client fixtures use numbered targets on one fixed port. Only the
    # responses come from the origin. No client request is forwarded.
    with port_lock(ADDR[1]), socket.create_server(ADDR) as listener:
        listener.settimeout(timeout)
        for name, cmd in CLIENTS.items():
            count = 0
            for wire, data, body_start, reset in captures:
                get = b"200 %d\n" % len(data) + data
                expected = b"200 0\n" + get + b"205 0\n" + get
                for parts in schedules(wire, data, body_start, reset):
                    try:
                        with process(cmd, METHODS) as client, peer(listener) as (conn, reader):
                            for i, method in enumerate(METHODS, 1):
                                request(reader, method, i)
                            for part in parts:
                                conn.sendall(part)
                            result(client, expected)
                    except Exception as error:
                        raise RuntimeError((engine, name, len(data), list(map(len, parts)))) from error
                    count += 1
            print(engine, "responses passed", count, "pipelines in the", name, "client", flush=True)


def replay_cuts(capture, cuts, timeout):
    """Map TLC's terminal failure states to exact prefixes of the observed 205."""
    wire, data, start, framing = capture
    assert framing == "chunked" and wire[start:start + 5] == b"0\r\n\r\n"
    complete = b"200 0\n200 %d\n" % len(data) + data
    with port_lock(ADDR[1]), socket.create_server(ADDR) as listener:
        listener.settimeout(timeout)
        for name, cmd in CLIENTS.items():
            for offset in cuts:
                with process(cmd, METHODS) as client, peer(listener) as (conn, reader):
                    for i, method in enumerate(METHODS, 1):
                        request(reader, method, i)
                    conn.sendall(wire[:start + offset])
                    conn.shutdown(socket.SHUT_WR)
                    result(client, complete, 1)
            print(name, "withheld the 205 at offsets", cuts)


def replay_fields(engine, captures, timeout):
    """Check ordered, normalized final fields and body against the original byte stream."""
    with port_lock(ADDR[1]), socket.create_server(ADDR) as listener:
        listener.settimeout(timeout)
        for name, cmd in CLIENTS.items():
            for methods, wire, expected in captures:
                with process(cmd, methods, fields=True) as client, peer(listener) as (conn, reader):
                    for i, method in enumerate(methods, 1):
                        request(reader, method, i)
                    conn.sendall(wire)
                    result(client, expected)
            print(engine, len(captures), "ordered field pipelines passed in the", name, "client", flush=True)


def replay_sections(engine, captures, timeout):
    """Compare two distinct field blocks and the first byte of the next response."""
    methods = ["GET", "GET"]
    with port_lock(ADDR[1]), socket.create_server(ADDR) as listener:
        listener.settimeout(timeout)
        for name, cmd in CLIENTS.items():
            incomplete = 0
            for wire, expected, cut in captures:
                for end in ([None, cut] if cut is not None else [None]):
                    with process(cmd, methods, sections=True) as client, peer(listener) as (conn, reader):
                        for i, method in enumerate(methods, 1):
                            request(reader, method, i)
                        conn.sendall(wire[:end])
                        conn.shutdown(socket.SHUT_WR)
                        if end is None:
                            result(client, expected)
                        else:
                            result(client, b"", 1)
                            incomplete += 1
            print(engine, name, len(captures), "section replays and", incomplete, "early EOF controls", flush=True)
