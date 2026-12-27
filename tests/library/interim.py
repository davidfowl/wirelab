"""Show each interim reply to the caller as it arrives, in all three clients.

103 Early Hints exist to be used before the final reply. So the peer here sends one
hint and waits for the client program to print it before it sends anything else. The
fields must match, and must not turn up in the next hint or in the final reply.

Run `python -m tests.library.interim`, with the names of the clients to try fewer
than three."""
import socket
import subprocess
import sys

from tests.library.clients import STREAMING

LINK = b"Link: </a.css>; rel=preload\r\n"
HINT = b"HTTP/1.1 103 Early Hints\r\n" + LINK + b"\r\n"
OTHER = b"HTTP/1.1 103 \r\nX-Two:2\r\nLink: </b>\r\nX-Two: 3\r\n\r\n"
GRANT = b"HTTP/1.1 100 Continue\r\nX-Go: 1\r\n\r\n"
BARE = b"HTTP/1.1 102 Processing\r\n\r\n"
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n"
CHUNKED = b"2\r\nab\r\n0\r\n\r\n"
SEEN = {HINT: "103 link=</a.css>; rel=preload", OTHER: "103 x-two=2;link=</b>;x-two=3", GRANT: "100 x-go=1", BARE: "102 "}
FINAL = "final 200 content-length=2"
# How the client is used, which call must fail (0 for none), then what the peer does. It
# waits for bytes that end this way, or sends a reply. After an interim reply it waits
# for the client to print it. The number before a reply is the request that owns it.
CASES = [
    ("two hints before a reply", "get", 0, [b"\r\n\r\n", (0, HINT), (0, OTHER), (0, OK + b"ok")], "ready"),
    ("a hint with no fields", "get", 0, [b"\r\n\r\n", (0, HINT), (0, BARE), (0, OK + b"ok")], "ready"),
    ("16 hints", "get", 0, [b"\r\n\r\n", *[(0, HINT)] * 16, (0, OK + b"ok")], "ready"),
    ("17 hints", "get", 0, [b"\r\n\r\n", *[(0, HINT)] * 16, (None, HINT)], "closed"),
    ("hints while the client waits for 100", "expect", 0, [b"\r\n\r\n", (0, HINT), (0, GRANT), CHUNKED, (0, OTHER), (0, OK + b"ok")], "ready"),
    ("a hint during an upload", "upload", 0, [b"\r\n\r\n", (0, HINT), CHUNKED, (0, OTHER), (0, OK + b"ok")], "ready"),
    ("hints for two requests in a pipeline", "pipeline", 0,
     [b"/2 HTTP/1.1\r\nHost: 127.0.0.1:PORT\r\n\r\n", (0, HINT), (0, OK), (1, OTHER), (1, HINT), (1, OK + b"ok")], "ready"),
    ("a function that fails", "get", 2, [b"\r\n\r\n", (0, HINT), (0, OTHER)], "closed"),
    ("a function that fails on the 100", "expect", 2, [b"\r\n\r\n", (0, HINT), (0, GRANT)], "closed"),
    ("a function that fails during an upload", "upload", 1, [b"\r\n\r\n", (0, HINT)], "closed"),
    ("a function that fails in a pipeline", "pipeline", 1, [b"/2 HTTP/1.1\r\nHost: 127.0.0.1:PORT\r\n\r\n", (0, HINT)], "closed"),
]


def check(listener, name, command, cases=CASES):
    port = listener.getsockname()[1]
    for label, kind, stop, steps, state in cases:
        label = f"{name}, {label}"
        with subprocess.Popen([*command, "--interim", str(port), kind, str(stop)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as client, \
                listener.accept()[0] as peer:
            peer.settimeout(10)

            def printed():  # The libraries do not all keep the spelling of a field name.
                return client.stdout.readline().decode().rstrip("\n").lower()

            sent = b""
            for step in steps:
                if isinstance(step, bytes):
                    wanted = step.replace(b"PORT", b"%d" % port)
                    while wanted not in sent:
                        more = peer.recv(65536)
                        assert more, f"{label}: the client stopped after {sent[-100:]!r}"
                        sent += more
                    continue
                owner, reply = step
                peer.sendall(reply)
                if owner is None:
                    continue
                wanted = f"interim {owner} {SEEN[reply]}" if reply in SEEN else FINAL
                seen = printed()
                assert seen == wanted, f"{label}: printed {seen!r}, expected {wanted!r}"
            if state == "closed":  # At once, and not when the exchange runs out of time.
                try:
                    while more := peer.recv(65536):
                        sent += more
                except TimeoutError:
                    raise AssertionError(f"{label}: the connection is still open") from None
            seen = printed()
            assert seen == state, f"{label}: ended as {seen!r}, expected {state!r}"
            if kind == "expect" and state == "closed":
                assert b"ab" not in sent, f"{label}: sent the content"


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O for socket assertions")
    with socket.create_server(("127.0.0.1", 0)) as listener:
        listener.settimeout(10)
        for name in sys.argv[1:] or STREAMING:
            check(listener, name, STREAMING[name])
            print(f"{name}: {len(CASES)} exchanges with interim replies passed")
