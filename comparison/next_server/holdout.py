"""Checks set aside before either builder of #332 started.

    python -m comparison.next_server.holdout OUT.json [--only NAME] -- ./server

The command gets a port as its last argument and serves GET /, HEAD / and
POST /echo as in conformance/README.md. The bytes are those of our public
tests (tests/library/rfc9112.py, evidence/CVE-MATRIX.md). The judgement is
not. Those tests also hold our own servers to choices the RFCs leave open,
which only a builder who had read spec/ would know. A row here has one
answer under RFC 9110 or 9112, or is a server that stops serving others."""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading
import time

from tests.library import rfc9112 as rfc
from tests.library.rfc9112 import get, post, EOF, QUIET, CONTINUE, BODY, CHUNKS, HELLO, NEXT

TE = b"Transfer-Encoding: chunked\r\n"
FIVE = b"Content-Length: 5\r\n"
OK = (200, HELLO)
STATUS = re.compile(rb"HTTP/1\.[01] [1-5]\d\d [\t -~\x80-\xff]*")
ECHO = (200, BODY)

# Valid requests. Every reply is known, and the next request gets its own.
SERVE = [
    ("9110 §5.5", "bytes above 127 in a field value", get(b"X-A: caf\xe9 \x80\xff\r\n"), [OK, OK]),
    ("9110 §5.5", "an empty field value", get(b"X-A:\r\n"), [OK, OK]),
    ("9110 §5.1", "Content-Length in capitals", post(b"CONTENT-LENGTH: 5\r\n", BODY), [ECHO, OK]),
    ("9110 §5.1", "Transfer-Encoding in capitals", post(b"TRANSFER-ENCODING: Chunked\r\n", CHUNKS), [ECHO, OK]),
    ("9110 §2.5", "HTTP/1.9 is read as HTTP/1.1", get(version=b"HTTP/1.9"), [OK, OK]),
    ("9112 §3", "a request line of 8000 bytes", rfc.line(8000), [OK, OK]),
    ("9112 §3.2", "Host with an empty port", get(host=b"Host: x:\r\n"), [OK, OK]),
    ("9112 §3.2", "an IPv6 literal in Host", get(host=b"Host: [::1]:80\r\n"), [OK, OK]),
    ("9112 §3.2.2", "an absolute target", get(target=b"http://x/"), [OK, OK]),
    ("9112 §3.2.2", "an absolute target and a different Host", get(target=b"http://a.example/", host=b"Host: b.example\r\n"), [OK, OK]),
    ("9112 §5.1", "no space after the colon", get(host=b"Host:x\r\n"), [OK, OK]),
    ("9112 §5.1", "tabs around a length", post(b"Content-Length:\t 5 \t\r\n", BODY), [ECHO, OK]),
    ("9112 §6.3", "a POST with neither length nor coding", post(b""), [(200, b""), OK]),
    ("9112 §6.3", "a GET with a length is read to its end", get(FIVE) + BODY, [OK, OK]),
    ("9112 §6.3", "a GET with chunks is read to its end", get(TE) + CHUNKS, [OK, OK]),
    ("9112 §6.3", "a HEAD with a length is read to its end", get(FIVE, method=b"HEAD") + BODY, [(200, rfc.Head(12)), OK]),
    ("9110 §8.6", "a length of 5 with 40 leading zeros", post(b"Content-Length: " + b"0" * 40 + b"5\r\n", BODY), [ECHO, OK]),
    ("9112 §7.1", "chunk sizes in both cases of hex", post(TE, b"a\r\n0123456789\r\nB\r\n0123456789a\r\n0\r\n\r\n"), [(200, b"01234567890123456789a"), OK]),
    ("9112 §7.1", "a last chunk spelled 000", post(TE, b"5\r\n01234\r\n000\r\n\r\n"), [ECHO, OK]),
    ("9112 §7.1", "a chunk size with leading zeros", post(TE, b"0" * 12 + b"5\r\n01234\r\n0\r\n\r\n"), [ECHO, OK]),
    ("9110 §5.3", "no reply before the last LF", [b"GET / HTTP/1.1\r\nHost: x\r\n\r", QUIET, b"\n" + NEXT], [OK, OK]),
    ("9112 §9.6", "the client half-closes after a request", [get(), EOF], [OK]),
    ("9112 §9.6", "the client half-closes after two requests", [get() + post(FIVE, BODY), EOF], [OK, ECHO]),
    ("9112 §9.3.2", "three pipelined requests are answered in order", post(b"Content-Length: 3\r\n", b"one") + post(TE, b"3\r\ntwo\r\n0\r\n\r\n") + get(), [(200, b"one"), (200, b"two"), OK, OK]),
    ("9112 §9.6", "Connection: CLOSE in capitals", get(b"Connection: CLOSE\r\n"), [OK]),
    ("9110 §7.6.1", "close after another option", get(b"Connection: keep-alive, close\r\n"), [OK]),
    ("9110 §7.6.1", "close on a second Connection line", get(b"Connection: x\r\nConnection: close\r\n"), [OK]),
    ("9110 §5.6.1", "close between empty list elements", get(b"Connection: , close ,\r\n"), [OK]),
    ("9110 §7.6.1", "an option that only starts with close", get(b"Connection: closed\r\n"), [OK, OK]),
    ("9112 §9.3", "HTTP/1.0 without keep-alive closes", b"GET / HTTP/1.0\r\n\r\n", [OK]),
    ("9110 §10.1.1", "100-continue in capitals", [post(b"Expect: 100-CONTINUE\r\n" + FIVE), CONTINUE, BODY + NEXT], [ECHO, OK]),
    ("9110 §10.1.1", "100-continue with chunks", [post(b"Expect: 100-continue\r\n" + TE), CONTINUE, CHUNKS + NEXT], [ECHO, OK]),
    ("9110 §7.8", "an Upgrade to an unknown protocol", get(b"Connection: Upgrade\r\nUpgrade: made-up/1.0\r\n"), [OK, OK]),
]

# The first reply must not be a 2xx.
REFUSE = [
    ("9112 §3.2", "the same Host twice", get(host=b"Host: x\r\nHost: x\r\n")),
    ("9112 §3.2", "two different Hosts", get(host=b"Host: x\r\nhost: y\r\n")),
    ("9112 §3.2", "no Host", get(host=b"")),
    ("9112 §3.2", "no Host with an absolute target", get(target=b"http://x/", host=b"")),
    ("9112 §3.2", "a space inside Host", get(host=b"Host: x y\r\n")),
    ("9112 §3.1", "get in lower case is not GET", get(method=b"get")),
    ("9112 §2.3", "HTTP/1.1 in lower case", get(version=b"http/1.1")),
    ("9112 §5.1", "a space before the colon", get(b"X-A : 1\r\n")),
    ("9112 §5.1", "a tab before the colon", get(b"X-A\t: 1\r\n")),
    ("9112 §5.1", "a field line with no colon", get(b"X-A 1\r\n")),
    ("9112 §8", "the client stops inside a field line", [b"GET / HTTP/1.1\r\nHost: x\r\nX-A: 1", EOF]),
    ("9112 §8", "the client stops before the empty line", [b"GET / HTTP/1.1\r\nHost: x\r\n", EOF]),
]

# Nobody can say where this body ends. Not a 2xx, and nothing after it is served.
UNFRAMED = [
    ("9112 §6.3", "two different lengths", post(FIVE + b"Content-Length: 6\r\n", BODY)),
    ("9112 §6.3", "two different lengths in one field", post(b"Content-Length: 5, 6\r\n", BODY)),
    ("9112 §6.3", "an empty length", post(b"Content-Length:\r\n", BODY)),
    ("9112 §6.3", "a length with a plus", post(b"Content-Length: +5\r\n", BODY)),
    ("9112 §6.3", "a negative length", post(b"Content-Length: -5\r\n", BODY)),
    ("9112 §6.3", "a length with an underscore", post(b"Content-Length: 0_5\r\n", BODY)),
    ("9112 §6.3", "a length in Arabic-Indic digits", post(b"Content-Length: \xd9\xa5\r\n", BODY)),
    ("9112 §6.3", "chunked is not the last coding", post(b"Transfer-Encoding: chunked, gzip\r\n", CHUNKS)),
    ("9112 §6.1", "a coding we do not know", post(b"Transfer-Encoding: xchunked\r\n", CHUNKS)),
    ("9112 §6.1", "chunked twice", post(b"Transfer-Encoding: chunked, chunked\r\n", CHUNKS)),
    ("9112 §5.1", "a space before the colon of Transfer-Encoding", post(b"Transfer-Encoding : chunked\r\n" + FIVE, CHUNKS)),
    ("9110 §8.6", "a length of 2^64 + 5", post(b"Content-Length: 18446744073709551621\r\n", BODY)),
    ("9110 §8.6", "a length of 2^32 + 5", post(b"Content-Length: 4294967301\r\n", BODY)),
    ("9112 §7.1", "a chunk size of 2^64 + 5", post(TE, b"10000000000000005\r\n01234\r\n0\r\n\r\n")),
    ("9112 §7.1", "a chunk size of 2^32 + 5", post(TE, b"100000005\r\n01234\r\n0\r\n\r\n")),
    ("9112 §7.1", "a chunk size with 0x in front", post(TE, b"0x5\r\n01234\r\n0\r\n\r\n")),
    ("9112 §7.1", "a chunk size with a plus", post(TE, b"+5\r\n01234\r\n0\r\n\r\n")),
    ("9112 §7.1", "a negative chunk size", post(TE, b"-5\r\n01234\r\n0\r\n\r\n")),
    ("9112 §7.1", "an empty chunk size line", post(TE, b"\r\n01234\r\n0\r\n\r\n")),
    ("9112 §7.1", "chunk data longer than its size", post(TE, b"5\r\n01234XX0\r\n\r\n")),
]

# May be answered or refused. The connection must close, so the next request is not served.
LAST = [
    ("9112 §6.1", "a length and chunked together", post(FIVE + TE, CHUNKS)),
    ("9112 §6.1", "HTTP/1.0 with chunked", b"POST /echo HTTP/1.0\r\nConnection: keep-alive\r\n" + TE + b"\r\n" + CHUNKS),
]


def exchange(port, request):
    steps = request if isinstance(request, list) else [request + NEXT]
    return steps, rfc.converse(port, steps)


def wire(kind, port, request, wanted):
    steps, got = exchange(port, request)
    if kind == "serve":
        heads = tuple(i for i, (_, body) in enumerate(wanted) if isinstance(body, rfc.Head))
        finals = [r for r in rfc.replies(got, heads) if r.status >= 200]
        said = [r.status for r in finals]
        assert said == [status for status, _ in wanted], f"replies {said}"
        for reply, (_, body) in zip(finals, wanted):
            if isinstance(body, rfc.Head):
                assert not reply.body and reply.values(b"content-length") == [b"%d" % body.length], "a HEAD reply"
            else:
                assert reply.body == body, f"content {reply.body[:40]!r}"
    else:
        finals = [r for r in rfc.replies(got) if r.status >= 200]
        if kind != "last":
            assert not finals or finals[0].status >= 400, f"replies {[r.status for r in finals]}"
        if kind != "refuse":
            assert len(finals) <= 1, f"served what follows: {[r.status for r in finals]}"
    for reply in finals:
        assert STATUS.fullmatch(reply.line), f"status line {reply.line!r}"
        for name in ("field lines", "one framing", "interim", "date"):
            rfc.RULES[name](reply)


def alive(port, budget=2.0):
    """One GET on a new connection, answered in full within the budget."""
    start = time.monotonic()
    with socket.create_connection(("127.0.0.1", port), budget) as peer:
        peer.settimeout(budget)
        peer.sendall(NEXT)
        data = b""
        while piece := peer.recv(4096):
            data += piece
            assert time.monotonic() - start < budget, "slow reply"
    assert data.startswith(b"HTTP/1.1 200") and data.endswith(HELLO), f"reply {data[:40]!r}"


def crowd(port, n, first=b""):
    peers = []
    for i in range(n):
        # From many addresses, since a limit for each address is a fair choice.
        peer = socket.create_connection(("127.0.0.1", port), 5, (f"127.0.1.{1 + i % 250}", 0))
        if first:
            peer.sendall(first)
        peers.append(peer)
    return peers


def ended(peer, seconds):
    """Whether the server ends this connection in time. Any reply is read."""
    limit = time.monotonic() + seconds
    try:
        while (left := limit - time.monotonic()) > 0:
            peer.settimeout(left)
            if not peer.recv(65536):
                return True
    except socket.timeout:
        return False
    except OSError:
        return True
    return False


def slow_heads(port, pid):
    """100 clients have sent part of a head. Others are still served."""
    peers = crowd(port, 100, b"GET / HTTP/1.1\r\nHost: x\r\nX-A: ")
    for _ in range(3):
        alive(port)


def trickled_head(port, pid):
    """A head that arrives one byte at a time is not waited for without end."""
    with crowd(port, 1, b"GET / HTTP/1.1\r\nX-A: ")[0] as peer:
        limit = time.monotonic() + 90
        while time.monotonic() < limit:
            try:
                peer.sendall(b"a")
            except OSError:
                return
            if ended(peer, 1):
                return
        raise AssertionError("still waiting after 90 s")


def slow_bodies(port, pid):
    """100 clients have sent a head and no body. Others are still served."""
    peers = crowd(port, 100, post(b"Content-Length: 1000\r\n", b"a"))
    time.sleep(.3)
    for _ in range(3):
        alive(port)


def slow_readers(port, pid):
    """50 clients ask for 1 MiB back and read nothing. Others are still served."""
    size = 1 << 20
    peers = crowd(port, 50)

    def send(peer):
        try:
            peer.settimeout(5)
            peer.sendall(post(b"Content-Length: %d\r\n" % size, b"a" * size))
        except OSError:
            pass
    senders = [threading.Thread(target=send, args=(p,)) for p in peers]
    for t in senders:
        t.start()
    for t in senders:
        t.join()
    time.sleep(.5)
    for _ in range(3):
        alive(port)


def endless(prefix, unit):
    """Send without end. The server has to end the connection. It may first
    answer and read on for a while, so that the answer is not lost."""
    def check(port, pid):
        with crowd(port, 1, prefix)[0] as peer:
            peer.settimeout(.2)
            limit = time.monotonic() + 60
            while time.monotonic() < limit:
                try:
                    peer.send(unit)
                except socket.timeout:
                    if ended(peer, .2):
                        break
                except OSError:
                    break
            else:
                raise AssertionError("still open after 60 s")
        alive(port)
    return check


def full_heap(port, pid):
    """400 clients each send all but the last byte of 1 MiB. The server lives."""
    size = 1 << 20
    head, piece = post(b"Content-Length: %d\r\n" % size), b"a" * 65536

    def send(peers):
        for peer in peers:
            try:
                peer.settimeout(2)
                peer.sendall(head)
                for i in range(16):
                    peer.sendall(piece if i < 15 else piece[1:])
            except OSError:
                pass
    peers = crowd(port, 400)
    senders = [threading.Thread(target=send, args=(peers[i::20],)) for i in range(20)]
    for t in senders:
        t.start()
    for t in senders:
        t.join()
    for peer in peers:
        peer.close()
    time.sleep(1)
    for _ in range(3):
        alive(port, 5)


def many_pipelined(port, pid):
    """20,000 GETs in one stream. The replies are right as far as they go."""
    n = 20000
    with crowd(port, 1)[0] as peer:
        def send():
            try:
                peer.sendall(get() * n + NEXT)
            except OSError:
                pass
        t = threading.Thread(target=send)
        t.start()
        peer.settimeout(20)
        got = bytearray()
        try:
            while piece := peer.recv(1 << 20):
                got += piece
        except ConnectionResetError:
            pass
        t.join()
    count = got.count(b"HTTP/1.1 200")
    assert count and got.count(HELLO) >= count - 1, f"{count} replies"
    assert count == n + 1 or b"onnection: close" in got, f"stopped after {count} without saying so"
    alive(port)


def abandoned(port, pid):
    """500 clients reset the connection during a reply. No descriptor stays behind."""
    folder = f"/proc/{pid}/fd"
    alive(port)
    time.sleep(.5)
    before = len(os.listdir(folder))
    size = 200000
    for _ in range(500):
        with socket.create_connection(("127.0.0.1", port), 5) as peer:
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
            try:
                peer.sendall(post(b"Content-Length: %d\r\n" % size, b"a" * size))
                peer.recv(10)
            except OSError:
                pass
    limit = time.monotonic() + 15
    while (now := len(os.listdir(folder))) > before + 5 and time.monotonic() < limit:
        time.sleep(.2)
    assert now <= before + 5, f"{now} descriptors, {before} before"
    alive(port)


H = b"GET / HTTP/1.1\r\nHost: x\r\n"
STAYS_UP = [
    ("slow heads", slow_heads),
    ("a trickled head", trickled_head),
    ("slow bodies", slow_bodies),
    ("slow readers", slow_readers),
    ("an endless field line", endless(H + b"X-A: ", b"a" * 65536)),
    ("endless field lines", endless(H, b"X-A: 1\r\n" * 8192)),
    ("an endless chunk extension", endless(post(TE) + b"5;", b"a" * 65536)),
    ("an endless chunk size of zeros", endless(post(TE), b"0" * 65536)),
    ("endless trailers", endless(post(TE) + b"0\r\n", b"X-A: 1\r\n" * 8192)),
    ("an endless chunked body", endless(post(TE), b"10000\r\n" + b"a" * 65536 + b"\r\n")),
    ("unfinished uploads larger than the heap", full_heap),
    ("20,000 pipelined requests", many_pipelined),
    ("clients that reset during a reply", abandoned),
]


class Host:
    def __init__(self, command):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        self.process = subprocess.Popen([*command, str(self.port)], start_new_session=True,
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        until = time.monotonic() + 20
        while True:
            try:
                socket.create_connection(("127.0.0.1", self.port), 1).close()
                return
            except OSError:
                assert self.process.poll() is None and time.monotonic() < until, "did not start"
                time.sleep(.05)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        try:
            os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.process.wait()


def one(command, group, section, name, check):
    row = dict(group=group, section=section, name=name, passed=True)
    try:
        with Host(command) as host:
            check(host)
            assert host.process.poll() is None, "the server exited"
    except Exception as error:
        row.update(passed=False, saw=f"{type(error).__name__}: {error}"[:200])
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--only")
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()
    rows = []

    def add(row):
        rows.append(row)
        print("ok  " if row["passed"] else "FAIL", row["group"], row["section"], row["name"], row.get("saw", ""), flush=True)
    # The wire rows share one process. A row that kills it fails, and the next gets a new one.
    host = None
    for kind, table in (("serve", SERVE), ("refuse", REFUSE), ("unframed", UNFRAMED), ("last", LAST)):
        for section, name, request, *wanted in table:
            if args.only and args.only != name:
                continue
            row = dict(group=kind, section=section, name=name, passed=True)
            try:
                if host is None or host.process.poll() is not None:
                    host = Host(args.command)
                wire(kind, host.port, request, wanted[0] if wanted else None)
                assert host.process.poll() is None, "the server exited"
            except Exception as error:
                row.update(passed=False, saw=f"{type(error).__name__}: {error}"[:200])
            add(row)
    if host:
        host.__exit__()
    for name, check in STAYS_UP:
        if not args.only or args.only == name:
            add(one(args.command, "stays up", "", name, lambda h: check(h.port, h.process.pid)))
    args.out.write_text(json.dumps(rows, indent=1) + "\n")
    print(sum(r["passed"] for r in rows), "of", len(rows))


if __name__ == "__main__":
    sys.exit(main())
