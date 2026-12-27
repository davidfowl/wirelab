"""Send trailers after a streamed upload, with the same bytes from all three clients.

A trailer carries something the sender knows only at the end, such as a digest.
The client announces the names first (RFC 9110 §6.6.2). If the fields turn out to
be wrong, it must stop before the last chunk. The server then sees an upload that
was cut short, never a complete request. The peer here checks every byte. After
that each of our servers must hand the trailers to its handler.

Run `python -m tests.library.upload_trailers`, with the names of the clients to
try fewer than three."""
import socket
import subprocess
import sys

from tests.library.clients import STREAMING

OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
REFUSED = b"HTTP/1.1 413 Final\r\nContent-Length: 2\r\n\r\nno"
NEXT = b"HTTP/1.1 204 No Content\r\n\r\n"
LONG = "v" * 8000
MANY = ",".join(f"X-{i}" for i in range(100))
# The announced names, the fields the caller then supplies, and the section on the wire.
# None means that nothing may follow the content.
CASES = [
    ("one", "X-Sum", ["X-Sum=1"], b"X-Sum: 1\r\n"),
    ("the fields in the caller's order", "X-Sum,Content-Digest", ["content-digest=a=:YQ==:", "X-Sum=1"],
     b"content-digest: a=:YQ==:\r\nX-Sum: 1\r\n"),
    ("a repeated field and an empty value", "X-Sum", ["X-Sum=1", "x-sum="], b"X-Sum: 1\r\nx-sum: \r\n"),
    ("an announced field left out", "X-Sum,Server-Timing,Repr-Digest", ["X-Sum=1"], b"X-Sum: 1\r\n"),
    ("no fields", "X-Sum", [], b""),
    ("100 names", MANY, ["X-7=1"], b"X-7: 1\r\n"),
    ("100 fields", "X-Sum", ["X-Sum=1"] * 100, b"X-Sum: 1\r\n" * 100),
    ("101 fields", "X-Sum", ["X-Sum=1"] * 101, None),
    ("a section over 64 KiB", "X-Sum", ["X-Sum=" + LONG] * 9, None),
    ("a line over 8 KiB", "X-Sum", ["X-Sum=" + LONG + "v" * 200], None),
    ("a field that was not announced", "X-Sum", ["X-Other=1"], None),
    ("a framing field after a good one", "X-Sum", ["X-Sum=1", "Content-Length=1"], None),
    ("a line break in a value", "X-Sum", ["X-Sum=1\rX-Sum: 2"], None),
    ("a value outside ASCII", "X-Sum", ["X-Sum=\u00e9"], None),
    ("a space in a name", "X-Sum", ["X-Sum =1"], None),
    ("a failed callback", "X-Sum", "!", None),
]
# Refused before the first byte of the request.
NAMES = [
    ("no names", ""), ("a framing field", "Content-Length"), ("a field for the head", "Authorization"), ("an empty extension", "X-"),
    ("a space", "X Sum"), ("a space in an extension", "X-A B"), ("a line break", "X-A\r\nX-B"), ("a name twice", "X-A,x-a"),
    ("an empty name", "X-A,,X-B"), ("101 names", MANY + ",X-100"), ("a line over 8 KiB", ",".join(f"X-{i}{LONG}" for i in range(2))),
]
EARLY = "a final reply during the upload"


def names():
    """The cases that evidence/RFC9112.md may cite."""
    return {case[0] for case in CASES} | {name for name, _ in NAMES}


def until(peer, end):
    """Everything up to this ending. Less if the client ends its side or falls silent."""
    data = b""
    try:
        while not data.endswith(end) and (more := peer.recv(65536)):
            data += more
    except TimeoutError:
        pass
    return data


def start(command, port, names, fields):
    text = fields if isinstance(fields, str) else "".join(field + "\n" for field in fields)
    return subprocess.Popen([*command, "--upload-trailers", str(port), names, text], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def report(client, label):
    seen = client.communicate(timeout=20)[0].decode().split()
    assert client.returncode == 0, f"{label}: exited with {client.returncode}"
    return seen


def check(listener, name, command, cases=CASES, announcements=NAMES):
    port = listener.getsockname()[1]
    for kind, names, fields, section in cases:
        label = f"{name}, {kind}"
        with start(command, port, names, fields) as client, listener.accept()[0] as peer:
            peer.settimeout(10)
            wanted = (b"POST /echo HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nTransfer-Encoding: chunked\r\nTrailer: %s\r\n\r\n2\r\nab\r\n"
                      % (port, names.replace(",", ", ").encode()))
            if section is None:
                seen = until(peer, b"\0")
                assert seen == wanted, f"{label}: wrote {seen[-200:]!r}"
                assert report(client, label) == ["0", "0"], label
                continue
            seen = until(peer, wanted + b"0\r\n" + section + b"\r\n")
            assert seen == wanted + b"0\r\n" + section + b"\r\n", f"{label}: wrote {seen[-200:]!r}"
            peer.sendall(OK)
            seen = until(peer, b"\r\n\r\n")
            assert seen == b"GET /next HTTP/1.1\r\nHost: 127.0.0.1:%d\r\n\r\n" % port, f"{label}: then wrote {seen!r}"
            peer.sendall(NEXT)
            seen = report(client, label)
            assert seen == ["200", "204", "ok"], f"{label}: {seen}"
    # The source has 98 more bytes, one every 50 ms. The refusal must end it long before that.
    label = f"{name}, {EARLY}"
    with start(command, port, "X-Sum", "?") as client, listener.accept()[0] as peer:
        peer.settimeout(10)
        assert until(peer, b"\r\nab\r\n").endswith(b"\r\nTrailer: X-Sum\r\n\r\n2\r\nab\r\n"), label
        peer.sendall(REFUSED)
        seen = until(peer, b"\0")
        count = len(seen) // 6
        assert count < 50 and seen == b"1\r\nc\r\n" * count, f"{label}: then wrote {seen[-100:]!r}"
        seen = report(client, label)
        assert seen == ["413", "0", "no"], f"{label}: {seen}"
    for kind, names in announcements:
        label = f"{name}, announcing {kind}"
        with start(command, port, names, []) as client, listener.accept()[0] as peer:
            peer.settimeout(10)
            seen = until(peer, b"\r\n\r\n")
            # A refusal leaves the connection ready, so the next request is the first one.
            if seen:
                assert seen.startswith(b"GET /next HTTP/1.1\r\n"), f"{label}: wrote {seen[:200]!r}"
                peer.sendall(NEXT)
            seen = report(client, label)
            assert seen == ["0", "204"], f"{label}: {seen}"


def deliver(name, command, origin, port):
    """The handler counts its trailers. A lost one, or one taken for a header, changes the count."""
    for count in (0, 1, 3):
        with start(command, port, "X-Sum,Content-Digest", ["X-Sum=1", "Content-Digest=a=:YQ==:", "X-Sum=2"][:count]) as client:
            label = f"{name} to {origin}, {count} trailers"
            seen = report(client, label)
            assert seen == ["200", "204", f"abend:{count}"], f"{label}: {seen}"


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for socket assertions")
    chosen = {name: STREAMING[name] for name in sys.argv[1:] or STREAMING}
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(10)
        for name, command in chosen.items():
            check(listener, name, command)
            print(f"{name}: {len(CASES)} trailer sections, an early reply and {len(NAMES)} refused announcements passed")
    # Imported here so that the byte checks run without the server hosts.
    from tests.library.duplex import host
    for origin in ("csharp", "blood", "rattle"):
        with host(origin, "normal") as port:
            for name, command in chosen.items():
                deliver(name, command, origin, port)
        print(f"{origin} handlers received the trailers from {', '.join(chosen)}")
