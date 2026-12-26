"""A handler returns 426. RFC 9110 §7.8 requires an Upgrade field on it.

The library writes the field, from the protocol the listener is configured
with, and lists it in Connection. Without a protocol there is nothing to
name, so the reply is a closing 500. See spec/HANDOFF.md."""
import sys

from tests.interop import server
from tests.library.handlers import APPS
from tests.library.targets import ask

PROTOCOL = b"fixture/1"
NEXT = b"GET /other HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n"
TE = b"Connection: TE\r\nTE: trailers\r\n"
ROOM = 100 - 4  # Date, Connection, Upgrade and Content-Length


def one(data, method=b"GET", interim=False):
    """Take one reply. Give its status, its field lines, its content and the rest."""
    head, _, data = data.partition(b"\r\n\r\n")
    lines = head.split(b"\r\n")
    status = int(lines[0][9:12])
    low = [line.lower() for line in lines[1:]]
    body = b""
    if interim or method == b"HEAD":
        pass
    elif b"transfer-encoding: chunked" in low:
        while True:
            size, _, data = data.partition(b"\r\n")
            count = int(size, 16)
            if count == 0:
                break
            body, data = body + data[:count], data[count + 2:]
        while True:
            line, _, data = data.partition(b"\r\n")
            if not line:
                break
            body += b"|" + line
    else:
        size = [int(line[15:]) for line in low if line.startswith(b"content-length:")]
        body, data = (data[:size[0]], data[size[0]:]) if size else (data, b"")
    return status, lines[1:], body, data


def cases(streaming):
    fixed, chunked = [b"Content-Length: 3"], [b"Transfer-Encoding: chunked"]
    planned = [b"X-Test: planned"]
    for method in (b"GET", b"HEAD", b"POST"):
        yield f"a 426 to {method.decode()}", method, b"/plain", b"", planned + fixed, b"abc"
    yield "a matching offer that the handler declines", b"GET", b"/plain", b"Connection: Upgrade\r\nUpgrade: fixture/1\r\n", planned + fixed, b"abc"
    yield "known length", b"GET", b"/fixed", b"", planned + fixed, b"abc"
    yield "known length, HEAD", b"HEAD", b"/fixed", b"", planned + fixed, b"abc"
    yield "unknown length", b"GET", b"/stream", b"", planned + chunked, b"abc"
    yield "unknown length, HEAD", b"HEAD", b"/stream", b"", planned, b"abc"
    yield "trailers", b"GET", b"/tail", TE, planned + chunked + [b"Trailer: X-End"], b"abc|X-End: yes"
    yield "after a hint", b"GET", b"/hint", b"", planned + fixed, b"abc"
    if streaming:
        yield "duplex", b"POST", b"/duplex", b"", planned + chunked, b"abc"


def check_reply(name, label, port, method, path, version, extra, content, protocol, close, hint):
    wire = method + b" " + path + b" HTTP/" + version + b"\r\nHost: x\r\n" + extra
    wire += b"Connection: close\r\n" * close
    wire += b"Content-Length: 0\r\n" * (method == b"POST") + b"\r\n"
    data = ask(port, wire + NEXT)
    what = f"{name}: {label}, HTTP/{version.decode()}, {'close' if close else 'reuse'}"
    if hint:
        status, _, _, data = one(data, interim=True)
        assert status == 103, f"{what}: status {status} in place of the hint"
    status, lines, body, rest = one(data, method)
    lines = [line for line in lines if not line.startswith(b"Date: ")]
    if protocol is None:
        assert status == 500, f"{what}: status {status} without a protocol to name"
        assert sorted(lines) == [b"Connection: close", b"Content-Length: 0"] and body == rest == b"", f"{what}: {lines} {body} {rest[:60]}"
        return
    closing = close or version == b"1.0"
    fields, expected = extra_fields(content, version, method)
    wanted = [b"Upgrade: " + protocol, b"Connection: close, Upgrade" if closing else b"Connection: Upgrade", *fields]
    assert status == 426, f"{what}: status {status}"
    assert sorted(lines) == sorted(wanted), f"{what}: {sorted(lines)}"
    assert body == expected, f"{what}: {body}"
    if closing:
        assert rest == b"", f"{what}: {rest[:60]} after a closing reply"
    else:
        status, lines, body, rest = one(rest)
        assert (status, body, rest) == (200, b"abc", b""), f"{what}: successor {status} {body} {rest}"
        assert not any(line.lower().startswith(b"upgrade") for line in lines), f"{what}: Upgrade on a 200"


def extra_fields(content, version, method):
    fields, body = content
    if version == b"1.0":
        # No chunks and no trailers for HTTP/1.0. The close ends the content.
        fields = [line for line in fields if not line.startswith((b"Transfer-Encoding", b"Trailer"))]
        if b"X-End" in body:
            fields.append(b"Content-Length: 3")
        body = body.partition(b"|")[0]
    return fields, b"" if method == b"HEAD" else body


def names():
    """Every name evidence/RFC9112.md may cite from this file."""
    return {case[0] for case in cases(True)}


def check(name):
    command, port = APPS[name]
    counts = []
    for protocol in (None, PROTOCOL):
        for mode in ("buffered", "streaming"):
            total = 0
            argument = "-" if protocol is None else protocol.decode()
            with server(command + ["--upgrade-required", str(port), argument, mode], port):
                for label, method, path, extra, fields, body in cases(mode == "streaming" and name not in ("rattle", "rust")):
                    for version in (b"1.1", b"1.0"):
                        for close in (False, True):
                            hint = path == b"/hint" and version == b"1.1"
                            check_reply(name, f"{mode}, {label}", port, method, path, version, extra, (fields, body), protocol, close, hint)
                            total += 1
                # The name stays reserved, also on a 426.
                status, lines, body, rest = one(ask(port, b"GET /named HTTP/1.1\r\nHost: x\r\n\r\n" + NEXT))
                assert status == 500 and rest == b"" and not any(line.startswith(b"Upgrade") for line in lines), f"{name}: a handler wrote Upgrade: {status} {lines}"
                # The two generated lines count toward the 100 fields of a section.
                for count in (ROOM, ROOM + 1):
                    for close in (b"", b"Connection: close\r\n"):
                        status, lines, body, rest = one(ask(port, b"GET /count/%d HTTP/1.1\r\nHost: x\r\n" % count + close + b"\r\n" + NEXT))
                        fits = protocol is not None and count == ROOM
                        assert status == (426 if fits else 500), f"{name}: {count} fields on a 426: status {status}"
                        assert len(lines) == (100 if fits else 3), f"{name}: {count} fields on a 426: {len(lines)} lines"
            counts.append(total)
    print(name, f"named its protocol on {sum(counts[2:])} replies with 426 and refused {sum(counts[:2])} without one", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for assertions")
    for language in sys.argv[1:] or ("csharp", "blood", "rattle"):
        check(language)
