"""Check the connection pool of the three public clients (spec/CLIENT-POOL.md).

The test adapter holds one pool and takes commands on its standard input. The peer here is
one thread that decides when each connection is accepted, answered, closed or written to, so
every case has one order of events. No request may arrive twice in any case."""
from collections import Counter
import os
import queue
import random
import re
import select
import socket
import subprocess
import sys
import threading
import time

from tests.library.clients import STREAMING

TIMEOUT = 10
QUIET = 0.3  # How long to watch for something that must not happen.
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"


class Connection:
    def __init__(self, peer, seen):
        self.peer, self.seen, self.data = peer, seen, b""
        peer.settimeout(TIMEOUT)

    def more(self, size=4096):
        part = self.peer.recv(size)
        assert part, "closed too soon"
        return part

    def request(self):
        """Read one request and return its path."""
        while (end := self.data.find(b"\r\n\r\n")) < 0:
            part = self.peer.recv(4096)
            assert part, f"closed in the middle of a request: {self.data!r}"
            self.data += part
        head, self.data = self.data[:end], self.data[end + 4:]
        match = re.fullmatch(rb"(GET|POST|PUT) (/\S*) HTTP/1\.1", head.split(b"\r\n")[0])
        assert match, f"sent {head!r}"
        size = 2 if match[1] != b"GET" else 0
        while len(self.data) < size:
            part = self.peer.recv(4096)
            assert part, "closed in the middle of the content"
            self.data += part
        assert self.data[:size] == b"ok"[:size], f"content {self.data[:size]!r}"
        self.data = self.data[size:]
        path = match[2].decode()
        self.seen[path] += 1
        return path

    def upload(self, path):
        """Read a streamed request and return its content and trailers. The content is None if it was cut."""
        while b"\r\n\r\n" not in self.data:
            self.data += self.more()
        head, self.data = self.data.split(b"\r\n\r\n", 1)
        assert head.startswith(f"{'PUT' if path.startswith('/upput') else 'POST'} {path} ".encode()), f"sent {head!r}"
        self.seen[path] += 1
        length = re.search(rb"\r\nContent-Length: (\d+)", head)
        assert bool(length) == path.startswith("/upfixed"), f"wrong framing: {head!r}"
        body = bytearray()

        def take(size):
            while len(self.data) < size:
                part = self.peer.recv(1 << 18)
                if not part:
                    raise EOFError
                self.data += part
            part, self.data = self.data[:size], self.data[size:]
            return part

        def line():
            text = b""
            while not text.endswith(b"\r\n"):
                text += take(1)
            return text[:-2]

        try:
            if length:
                return take(int(length[1])), []
            assert b"\r\nTransfer-Encoding: chunked" in head, head
            while size := int(line(), 16):
                body += take(size)
                assert take(2) == b"\r\n"
            trailers = []
            while field := line():
                trailers.append(field)
            return bytes(body), trailers
        except (EOFError, ConnectionResetError):
            return None, []

    def answer(self, reply=OK):
        self.peer.sendall(reply)

    def expect(self, path, reply=OK):
        actual = self.request()
        assert actual == path, f"got {actual}, expected {path}"
        self.answer(reply)

    def rest(self):
        """Take what was on its way, and then the end."""
        while self.peer.recv(65536):
            pass

    def ended(self):
        """The client closes, and sends nothing first."""
        try:
            rest = self.peer.recv(100)
        except ConnectionResetError:
            rest = b""
        except TimeoutError:
            raise AssertionError("the client left the connection open") from None
        assert not self.data + rest, f"sent {self.data + rest!r}"

    def silent_after(self, end):
        """The request goes on, but this end does not come."""
        while select.select([self.peer], [], [], QUIET)[0]:
            self.data += self.more()
        assert end not in self.data, "looks complete"

    def silent(self):
        assert not self.data and not select.select([self.peer], [], [], QUIET)[0], "sent or closed too soon"


class Bench:
    """A pool in the adapter, and the origin that it talks to."""

    def __init__(self, command, most=1, idle=60000, wait=5000, extra=()):
        self.again = "again" in extra
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(TIMEOUT)
        self.seen, self.made, self.lines = Counter(), [], queue.Queue()
        port = self.listener.getsockname()[1]
        self.proc = subprocess.Popen([*command, "--pool", *map(str, (port, most, idle, wait)), *extra], text=True,
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=self.collect, daemon=True).start()

    def collect(self):
        for line in self.proc.stdout:
            self.lines.put(line.strip())
        self.lines.put(None)

    def __enter__(self):
        return self

    def __exit__(self, kind, *_):
        try:
            if kind is None:
                self.proc.stdin.close()
                assert self.proc.wait(TIMEOUT) == 0, f"exit {self.proc.returncode}"
                assert self.lines.get(timeout=TIMEOUT) is None, "one more line at the end"
                twice = [path for path, count in self.seen.items() if count > 1]
                assert self.again or not twice, f"sent twice: {twice}"
        finally:
            self.proc.kill()
            self.proc.wait()
            self.listener.close()
            for connection in self.made:
                connection.peer.close()

    def tell(self, *lines):
        for line in lines:
            self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def accept(self):
        self.made.append(Connection(self.listener.accept()[0], self.seen))
        return self.made[-1]

    def says(self, *lines):
        """These lines come next, in any order."""
        try:
            actual = [self.lines.get(timeout=TIMEOUT) for _ in lines]
        except queue.Empty:
            raise AssertionError(f"no line, expected {lines}") from None
        # Who drops a request in Rattle is told nothing, so its adapter cannot say more.
        dropped = {str(line).split(" ")[0] for line in actual if str(line).endswith(" dropped")}
        wanted = [line.split(" ")[0] + " dropped" if line.endswith(" cancelled") and line.split(" ")[0] in dropped else line for line in lines]
        assert sorted(map(str, actual)) == sorted(wanted), f"said {actual}, expected {lines}"

    def nobody(self):
        assert not select.select([self.listener], [], [], QUIET)[0], "opened another connection"

    def one(self, path):
        """One request on a new connection, answered."""
        self.tell("send " + path)
        connection = self.accept()
        connection.expect(path)
        self.says(path + " 200")
        return connection


def reuse(command):
    with Bench(command, most=3) as bench:
        bench.nobody()
        first = bench.one("/1")
        for path in ("/2", "/3"):
            bench.tell("send " + path)
            first.expect(path)
            bench.says(path + " 200")
        bench.tell("post /4")
        first.expect("/4")
        bench.says("/4 200")
        bench.nobody()


def newest(command):
    with Bench(command, most=2) as bench:
        bench.tell("send /1")
        first = bench.accept()
        assert first.request() == "/1"
        second = bench.one("/2")
        first.answer()
        bench.says("/1 200")
        bench.tell("send /3")
        first.expect("/3")  # It was the last to come back.
        bench.says("/3 200")
        second.silent()


def maximum(command):
    with Bench(command, most=2, wait=60000) as bench:  # The wait is longer than TIMEOUT, so only a wakeup passes.
        bench.tell(*(f"send /{number}" for number in range(6)))
        both = [bench.accept(), bench.accept()]
        waiting = [connection.request() for connection in both]
        bench.nobody()
        for _ in range(2):  # Each answer lets one waiting request go.
            for index, connection in enumerate(both):
                connection.answer()
                bench.says(waiting[index] + " 200")
                waiting[index] = connection.request()
        for index, connection in enumerate(both):
            connection.answer()
            bench.says(waiting[index] + " 200")
        bench.nobody()


def full(command):
    with Bench(command, most=1, wait=300) as bench:
        bench.tell("send /1")
        only = bench.accept()
        assert only.request() == "/1"
        bench.tell("send /2")
        bench.says("/2 full")
        only.silent()
        only.answer()
        bench.says("/1 200")
        bench.tell("send /3")
        only.expect("/3")
        bench.says("/3 200")


def idle(command):
    with Bench(command, idle=200) as bench:
        old = bench.one("/1")
        time.sleep(0.6)
        bench.one("/2")
        old.ended()


def stale(command):
    for verb in ("send", "post"):
        with Bench(command) as bench:
            old = bench.one("/1")
            old.peer.close()
            time.sleep(0.05)  # The end has to reach the other socket.
            bench.tell(verb + " /2")
            bench.accept().expect("/2")
            bench.says("/2 200")


def chatter(command):
    for words in (OK, b"\r\n"):
        with Bench(command) as bench:
            old = bench.one("/1")
            old.answer(words)
            time.sleep(0.05)
            bench.tell("send /2")
            bench.accept().expect("/2")
            bench.says("/2 200")
            old.ended()


def once(command):
    """A request that was sent is never sent again, and its place in the pool is free after it."""
    for verb in ("send", "post"):
        for prior in (False, True):
            with Bench(command) as bench:
                if prior:
                    connection = bench.one("/0")
                    bench.tell(verb + " /1")
                else:
                    bench.tell(verb + " /1")
                    connection = bench.accept()
                assert connection.request() == "/1"
                connection.peer.close()
                bench.says("/1 failed ended")
                bench.nobody()
                bench.one("/2")


def again(command):
    """If the caller allows it, a request that is idempotent goes out a second time when a used connection ends in silence."""
    allowed = {"most": 1, "extra": ("again",)}
    for tell, path in (("send /1", "/1"), ("post /put", "/put")):
        with Bench(command, **allowed) as bench:
            old = bench.one("/0")
            bench.tell(tell)
            assert old.request() == path
            bench.tell("send /next")  # The place stays taken in between.
            old.peer.close()
            new = bench.accept()
            new.expect(path)
            bench.says(path + " 200")
            new.expect("/next")
            bench.says("/next 200")
            bench.nobody()
    # Once more, and then the caller decides.
    with Bench(command, **allowed) as bench:
        old = bench.one("/0")
        bench.tell("send /1")
        for connection in (old, None):
            connection = connection or bench.accept()
            assert connection.request() == "/1"
            connection.peer.close()
        bench.says("/1 failed ended")
        bench.nobody()
        bench.one("/2")


def not_again(command):
    """Not a method with an effect, not an upload, not on a new connection and not after a byte of a reply."""
    for tell, path, prior, reply in (("post /1", "/1", True, b""), ("send /1", "/1", False, b""), ("send /1", "/1", True, b"H"),
                                     ("send /1", "/1", True, b"HTTP/1.1 100 Continue\r\n\r\n"), ("send /upput-5000", "/upput-5000", True, b"")):
        with Bench(command, extra=("again",)) as bench:
            connection = bench.one("/0") if prior else None
            bench.tell(tell)
            connection = connection or bench.accept()
            assert (connection.upload(path)[0] is not None if path.startswith("/up") else connection.request() == path), "no request"
            if reply:
                connection.answer(reply)
            connection.peer.shutdown(socket.SHUT_WR)
            bench.says(path + " failed ended")
            bench.nobody()
            connection.peer.close()
            bench.one("/2")


def still_sent(command):
    """When no second connection opens, the first try still counts as sent."""
    with Bench(command, extra=("again",)) as bench:
        old = bench.one("/0")
        bench.tell("send /1")
        assert old.request() == "/1"
        bench.listener.close()
        old.peer.close()
        bench.says("/1 failed ended")


def shared_time(command):
    """The two tries have two seconds together."""
    with Bench(command, extra=("again",)) as bench:
        old = bench.one("/0")
        start = time.monotonic()
        bench.tell("send /1")
        assert old.request() == "/1"
        time.sleep(1.2)
        old.peer.close()
        new = bench.accept()
        assert new.request() == "/1"
        bench.says("/1 failed timedout")
        spent = time.monotonic() - start
        assert 1.8 < spent < 2.6, f"ended after {spent:.1f} s"
        new.ended()
        bench.one("/2")


def reasons(command):
    """The failure says who is to blame, although the peer has the request each time."""
    chunked = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
    for reply, ends, reason in ((b"SSH-2.0-OpenSSH_9\r\n\r\n", False, "badreply"), (b"SSH-2.0-OpenSSH_9\r\n\r\n", True, "badreply"),
                                (b"HTTP/1.1 101 Switching Protocols\r\n\r\n", False, "badreply"),
                                (OK.replace(b": 2", b": 99999999999"), False, "badreply"), (chunked + b"zz\r\n", False, "badreply"),
                                (chunked + b"2\r\nokay\r\n", False, "badreply"), (chunked + b"2\r\no", True, "ended"),
                                (OK[:-1], True, "ended"), (OK[:9], True, "ended")):
        with Bench(command) as bench:
            bench.tell("send /1")
            only = bench.accept()
            only.expect("/1", reply)
            if ends:
                only.peer.shutdown(socket.SHUT_WR)
            bench.says("/1 failed " + reason)
            only.ended()


def retired(command):
    """A connection that its client will not use again leaves the pool, and a waiting request gets its place."""
    for reply, said in ((OK.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n"), "/1 200"),
                        (OK.replace(b"/1.1", b"/1.0"), "/1 200"),
                        (OK.replace(b": 2", b": 2x"), "/1 failed badreply")):
        with Bench(command, wait=60000) as bench:  # The wait is longer than TIMEOUT, so only a wakeup passes.
            bench.tell("send /1")
            old = bench.accept()
            assert old.request() == "/1"
            bench.tell("send /2")
            bench.nobody()
            old.answer(reply)
            bench.accept().expect("/2")
            bench.says(said, "/2 200")
            old.ended()


def closing(command, reasons=("retired", "expired", "stale")):
    """A discarded connection counts until its close ends. The adapter holds every close until it reads "release"."""
    last = OK.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n")
    for why in reasons:
        with Bench(command, idle=200 if why == "expired" else 60000, extra=["held"]) as bench:
            first = "/a#b" if why == "refused" else "/1"
            bench.tell("send " + first)
            old = bench.accept()
            if why != "refused":
                old.expect(first, last if why == "retired" else OK)
            now = why in ("retired", "refused")  # The first request itself waits for the close.
            if now:
                bench.says("closing")
            else:
                bench.says("/1 200")
                if why == "stale":
                    old.peer.shutdown(socket.SHUT_WR)
                time.sleep(0.6 if why == "expired" else 0.05)
            bench.tell("send /2", "send /3")
            if not now:
                bench.says("closing")
            bench.nobody()
            old.silent()
            bench.tell("release")
            new = bench.accept()
            paths = [new.request()]
            new.answer()
            paths.append(new.request())
            new.answer()
            assert sorted(paths) == ["/2", "/3"], paths
            bench.says("/2 200", "/3 200", *[first + (" 200" if why == "retired" else " invalid")] * now)
            old.ended()


def unanswered(command):
    """The pool, not its client, closes a connection that never answered."""
    closing(command, ["refused"])


def spare(command):
    """One of two idle connections expires. The request that takes the other may be the one that has to close it."""
    with Bench(command, most=2, idle=1000, extra=["held"]) as bench:
        bench.tell("send /1", "send /2")
        old, used = bench.accept(), bench.accept()
        for connection in (old, used):
            path = connection.request()
            connection.answer()
            bench.says(path + " 200")
        time.sleep(0.6)
        bench.tell("send /3")
        used.expect("/3")
        bench.says("/3 200")
        time.sleep(0.6)
        bench.tell("send /4", "send /5")
        bench.says("closing")
        bench.nobody()
        old.silent()
        bench.tell("release")
        for _ in range(2):  # On either connection. The three pools differ in who goes first.
            ready = select.select([bench.listener, used.peer], [], [], TIMEOUT)[0]
            assert ready, "a request was forgotten"
            connection = used if used.peer in ready else bench.accept()
            path = connection.request()
            connection.answer()
            bench.says(path + " 200")
        old.ended()


def unreachable(command):
    """A connection that cannot be opened gives its place back."""
    with Bench(command, wait=2000) as bench:
        address = bench.listener.getsockname()
        bench.listener.close()
        bench.tell("send /1")
        bench.says("/1 unopened")
        bench.listener = socket.create_server(address)
        bench.listener.settimeout(TIMEOUT)
        bench.one("/2")


def fair(command):
    with Bench(command) as bench:
        bench.tell("send /1")
        only = bench.accept()
        assert only.request() == "/1"
        for path in ("/2", "/3"):
            bench.tell("send " + path)
            bench.nobody()  # Time to take its turn.
        only.answer()
        only.expect("/2")
        only.expect("/3")
        bench.says("/1 200", "/2 200", "/3 200")


def mute(command):
    """The peer reads the request and says nothing until the exchange times out."""
    for verb in ("send", "post"):
        with Bench(command) as bench:
            connection = bench.one("/0")
            bench.tell(verb + " /1")
            assert connection.request() == "/1"
            bench.says("/1 failed timedout")
            connection.ended()
            bench.nobody()
            bench.one("/2")


def refused(command):
    """The client refuses a bad target before a byte, on a new connection and on a used one."""
    with Bench(command) as bench:
        bench.tell("send /a#b")
        new = bench.accept()
        bench.says("/a#b invalid")
        new.peer.close()
        time.sleep(0.05)
        bench.tell("send /1")
        used = bench.accept()
        used.expect("/1")
        bench.says("/1 200")
        bench.tell("send /a#b")
        bench.says("/a#b invalid")
        bench.tell("send /2")
        used.expect("/2")
        bench.says("/2 200")


def both(command):
    """Two stale connections make room for two new ones, and no place is lost."""
    with Bench(command, most=2) as bench:
        for number in range(3):
            bench.tell(f"send /{number}a", f"send /{number}b")
            pair = [bench.accept(), bench.accept()]
            paths = [connection.request() for connection in pair]
            for connection in pair:
                connection.answer()
            bench.says(*(path + " 200" for path in paths))
            for connection in pair:
                connection.peer.close()
            time.sleep(0.05)


def timer(command):
    with Bench(command, idle=200) as bench:
        bench.one("/1").ended()


def wrapped(command):
    """Nobody can look for idle bytes in a stream that hides its socket."""
    with Bench(command, extra=["wrapped"]) as bench:
        for path in ("/1", "/2"):
            bench.one(path).ended()


def cancelled(command):
    """The adapter cancels after half a second."""
    with Bench(command) as bench:
        bench.tell("send /1")
        only = bench.accept()
        assert only.request() == "/1"
        bench.tell("cancel /2")
        bench.says("/2 cancelled")
        only.answer()
        bench.says("/1 200")
        bench.tell("cancel /3")
        assert only.request() == "/3"
        bench.says("/3 failed cancelled")
        only.ended()
        bench.one("/4")


def refused_early(command):
    """The client refuses a bad target at once. It takes no connection and leaves the pool as it was."""
    with Bench(command) as bench:
        bench.tell("send /a#b")
        bench.says("/a#b invalid")
        bench.nobody()
        used = bench.one("/1")
        bench.tell("send /a#b")
        bench.says("/a#b invalid")
        bench.tell("send /2")
        used.expect("/2")
        bench.says("/2 200")


def dropped(command):
    """The caller drops a request that waits for a connection, then one that waits for its reply."""
    with Bench(command) as bench:
        bench.tell("send /1")
        only = bench.accept()
        assert only.request() == "/1"
        bench.tell("drop /2", "now")
        bench.says("/2 cancelled")
        # The pool has seen this one before it is dropped.
        bench.tell("drop /5")
        time.sleep(0.05)
        bench.tell("now")
        bench.says("/5 cancelled")
        only.answer()
        bench.says("/1 200")
        only.silent()
        bench.tell("drop /3")
        assert only.request() == "/3"
        bench.tell("now")
        bench.says("/3 failed cancelled")
        only.peer.settimeout(1)  # Well before the exchange's own limit of two seconds would close it.
        only.ended()
        bench.one("/4")


def pieces(command):
    """A reply that arrives a byte at a time, after a hint and in chunks."""
    reply = (b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n"
             b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n1\r\no\r\n1\r\nk\r\n0\r\nX: y\r\n\r\n")
    with Bench(command) as bench:
        bench.tell("send /1")
        only = bench.accept()
        only.peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        assert only.request() == "/1"
        for byte in reply:
            only.answer(bytes([byte]))
            time.sleep(0.001)
        bench.says("/1 200")
        bench.tell("send /2")
        only.expect("/2")
        bench.says("/2 200")


def large(command):
    """Sixteen megabytes each way, to a peer that reads and writes slowly, then a refusal in the middle of an upload."""
    size = 16 << 20
    with Bench(command) as bench:
        # More than the kernel holds, so an upload cannot end before the peer reads.
        bench.listener.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 16)
        bench.tell("echo /1")
        only = bench.accept()
        while (end := only.data.find(b"\r\n\r\n")) < 0:
            only.data += only.more()
        head, body = only.data[:end], bytearray(only.data[end + 4:])
        assert f"content-length: {size}".encode() in head.lower(), head
        time.sleep(0.1)  # Both socket buffers fill up.
        while len(body) < size:
            body += only.more(65536)
        assert body == (bytes(range(251)) * (size // 251 + 1))[:size], "the content changed"
        only.answer(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % size)
        for start in range(0, size, 4 << 20):
            only.answer(body[start:start + (4 << 20)])
            time.sleep(0.02)
        bench.says("/1 200")
        only.data = b""
        bench.tell("send /2")
        only.expect("/2")
        bench.says("/2 200")
        bench.tell("echo /3")
        while b"\r\n\r\n" not in only.data:
            only.data += only.more()
        only.answer(b"HTTP/1.1 413 Content Too Large\r\nContent-Length: 0\r\n\r\n")
        bench.says("/3 413")  # The reply counts, although the upload never ended.
        only.rest()
        bench.one("/4")


def extra(command):
    """Bytes after a reply belong to no request, so its connection is not used again."""
    with Bench(command) as bench:
        bench.tell("send /1")
        old = bench.accept()
        old.expect("/1", OK + OK)
        bench.says("/1 200")
        old.ended()
        bench.one("/2")


def prompt(command):
    """The pool notices the end of an idle connection by itself, not at the next request."""
    with Bench(command) as bench:
        old = bench.one("/1")
        old.peer.shutdown(socket.SHUT_WR)
        old.ended()


def threads(command, count=1000):
    """Neither kind of waiting holds a thread: not for a reply, and not for a connection."""
    limit = 32  # C# has a thread pool of its own. A thread for each request would be a thousand.
    for most in (count, 1):
        with Bench(command, most=most, wait=60000) as bench:
            bench.listener.listen(count)
            bench.tell(*(f"send /{number}" for number in range(count)))
            held = [bench.accept() for _ in range(most)]
            paths = [connection.request() for connection in held]
            status = open(f"/proc/{bench.proc.pid}/status").read()
            running = int(re.search(r"Threads:\s+(\d+)", status)[1])
            assert running <= limit, f"{running} threads for {count} requests on {most} connections"
            for connection, path in zip(held, paths):
                connection.answer()
            for _ in range(count - most):
                held[0].request()
                held[0].answer()
            said = Counter(bench.lines.get(timeout=TIMEOUT).split()[1] for _ in range(count))
            assert said == {"200": count}, said


def close(command):
    with Bench(command, most=2) as bench:
        bench.tell("send /1")
        running = bench.accept()
        assert running.request() == "/1"
        resting = bench.one("/2")
        bench.tell("close")
        resting.ended()
        bench.tell("send /3")
        bench.says("/3 refused")
        running.silent()
        running.answer()
        bench.says("/1 200", "closed")
        running.ended()
        bench.nobody()


def waiter(command):
    """Closing also ends the wait of a request that has no connection yet."""
    with Bench(command) as bench:
        bench.tell("send /1")
        only = bench.accept()
        assert only.request() == "/1"
        bench.tell("send /2")
        bench.nobody()
        bench.tell("close")
        bench.says("/2 refused")
        only.answer()
        bench.says("/1 200", "closed")
        only.ended()


def storm(command, most=4, count=300):
    """Many requests, and a peer that ends connections at random. None arrives twice, and the maximum holds."""
    with Bench(command, most=most, wait=9000) as bench:
        chance, lock, alive, peak = random.Random(266), threading.Lock(), 0, 0
        errors = []

        def serve(connection):
            nonlocal alive
            try:
                while True:
                    connection.request()
                    connection.answer()
                    with lock:
                        stop = chance.random() < 0.2
                    if stop:
                        break
            except (AssertionError, OSError) as error:
                if "middle of a request: b''" not in str(error) and not isinstance(error, ConnectionError):
                    errors.append(error)
            with lock:
                alive -= 1  # Before the close, so that a new one can only be counted later.
            connection.peer.close()

        def listen():
            nonlocal alive, peak
            while True:
                try:
                    connection = bench.accept()
                except OSError:
                    return
                with lock:
                    alive += 1
                    peak = max(peak, alive)
                threading.Thread(target=serve, args=(connection,), daemon=True).start()

        threading.Thread(target=listen, daemon=True).start()
        bench.tell(*(f"send /{number}" for number in range(count)))
        said = Counter(bench.lines.get(timeout=30).split()[1] for _ in range(count))
        # A connection can end just after a request went out, so some may fail. None may be lost or wait forever.
        assert set(said) <= {"200", "failed"} and said["200"] > count / 2, said
        assert peak <= most, f"{peak} connections at once"
        assert not errors, errors[0]


def counted(size):
    return (bytes(range(251)) * (size // 251 + 1))[:size]


def head(size):
    return f"HTTP/1.1 200 OK\r\nContent-Length: {size}\r\n\r\n".encode()


def streams(command):
    """Content of every framing, both ways, on one connection."""
    names = ("/up", "/upfixed") if "--async" in command else ("/up", "/upfixed", "/uptrail")
    with Bench(command) as bench:
        only = bench.one("/1")
        for number, size in enumerate((0, 1, 300_000)):
            for path in (f"{name}{number}-{size}" for name in names):
                bench.tell("send " + path)
                body, trailers = only.upload(path)
                assert body == counted(size), f"{path}: other content"
                assert trailers == ([f"X-Count: {size}".encode()] if "trail" in path else []), trailers
                only.answer()
                bench.says(path + " 200")
            data = counted(size)
            chunks = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
            for at in range(0, size, 70_000):
                part = data[at:at + 70_000]
                chunks += b"%x\r\n%s\r\n" % (len(part), part)
            for form, reply in (("fixed", head(size) + data), ("chunks", chunks + b"0\r\n\r\n")):
                path = f"/down{form}-{size}"
                bench.tell("send " + path)
                only.expect(path, reply)
                bench.says(f"{path} 200 {size}")
        bench.nobody()


def held(command):
    """A download keeps its place until its last byte was read, and then the connection serves the next."""
    with Bench(command) as bench:
        bench.tell("send /down")
        only = bench.accept()
        only.expect("/down", head(100_000) + counted(100_000)[:99_999])
        bench.tell("send /2")
        only.silent()
        bench.nobody()
        only.answer(counted(100_000)[99_999:])
        bench.says("/down 200 100000")
        only.expect("/2")
        bench.says("/2 200")


def sink(command):
    """A destination that fails ends the exchange, and the next request opens a connection."""
    with Bench(command) as bench:
        bench.tell("send /badsink")
        only = bench.accept()
        only.expect("/badsink", head(100_000) + counted(1000))
        start = time.monotonic()
        bench.says("/badsink failed local")
        assert time.monotonic() - start < 1, "waited for the exchange timeout of two seconds"
        only.ended()
        bench.one("/2")


def source(command):
    """After a failed source the peer never sees a complete request."""
    with Bench(command) as bench:
        bench.tell("send /badsource")
        only = bench.accept()
        assert only.upload("/badsource") == (None, []), "the upload looks complete"
        bench.says("/badsource failed local")
        bench.one("/2")


def untouched(command):
    """The source is read only once a connection can carry it."""
    with Bench(command) as bench:
        only = bench.one("/1")
        only.peer.close()
        time.sleep(QUIET)
        bench.tell("send /up-5000")
        again = bench.accept()
        assert again.upload("/up-5000")[0] == counted(5000), "other content"
        again.answer()
        bench.says("/up-5000 200")


def stopped(command):
    """A download given up in the middle closes its connection and gives its place back."""
    with Bench(command) as bench:
        bench.tell("cancel /down")
        only = bench.accept()
        only.expect("/down", head(100_000) + counted(1000))
        bench.tell("send /2")
        start = time.monotonic()
        bench.says("/down failed cancelled")
        assert time.monotonic() - start < 1.2, "went on after half a second"
        only.ended()
        bench.accept().expect("/2")
        bench.says("/2 200")


def later(command):
    """The caller of a stream can answer "later". The others go on meanwhile, and the peer is held back."""
    with Bench(command, most=3) as bench:
        bench.tell(f"send /latedown-{BIG}")
        down = bench.accept()
        assert down.request() == f"/latedown-{BIG}"
        whole, sent = head(BIG) + counted(BIG), 0
        down.peer.setblocking(False)
        until = time.monotonic() + QUIET
        while time.monotonic() < until and sent < len(whole):
            try:
                sent += down.peer.send(whole[sent:sent + 65536])
                until = time.monotonic() + QUIET
            except BlockingIOError:
                time.sleep(0.01)
        assert sent < len(whole), "took all of it for a caller that takes nothing"
        bench.tell("send /lateup-5000")
        up = bench.accept()
        while b"\r\n\r\n" not in up.data:
            up.data += up.more()
        for _ in range(2):
            up.silent_after(b"0\r\n\r\n")
            assert counted(1000) in up.data, "the first part did not leave"
            bench.tell("nudge /lateup-5000")
        bench.one("/3")
        bench.tell("go /lateup-5000")
        assert up.upload("/lateup-5000")[0] == counted(5000), "other content"
        up.answer()
        bench.says("/lateup-5000 200")
        bench.tell(f"go /latedown-{BIG}")
        down.peer.settimeout(TIMEOUT)
        down.answer(whole[sent:])
        bench.says(f"/latedown-{BIG} 200 {BIG}")
        # The whole reply is there, but its caller is not.
        bench.tell("send /latedown-5000")
        down.expect("/latedown-5000", head(5000) + counted(5000))
        down.silent()
        bench.tell("nudge /latedown-5000", "go /latedown-5000")
        bench.says("/latedown-5000 200 5000")


def late(command):
    """Waiting for the caller counts against the time of an exchange, which is two seconds here."""
    with Bench(command) as bench:
        bench.tell("send /latedown-5000")
        only = bench.accept()
        only.expect("/latedown-5000", head(5000) + counted(5000)[:4999])
        start = time.monotonic()
        bench.says("/latedown-5000 failed timedout")
        assert 1 < time.monotonic() - start < 3, "at another time"
        only.ended()
        bench.tell("send /lateup-5000")
        assert bench.accept().upload("/lateup-5000") == (None, []), "the upload looks complete"
        bench.says("/lateup-5000 failed timedout")
        bench.one("/3")


def forgotten(command):
    """A caller opens a reply, never reads it and never gives it up. The exchange still ends in its two seconds."""
    with Bench(command, wait=5000) as bench:
        bench.tell("open /down-9")
        only = bench.accept()
        only.expect("/down-9", head(5000) + counted(5000))
        start = time.monotonic()
        bench.says("/down-9 opened 200")
        bench.tell("send /2")
        only.ended()
        assert 1 < time.monotonic() - start < 3, "at another time"
        bench.accept().expect("/2")
        bench.says("/2 200")


def left(command):
    """A download dropped in the middle, while its caller waits, closes the connection."""
    with Bench(command) as bench:
        bench.tell("drop /latedown")
        only = bench.accept()
        only.expect("/latedown", head(100_000) + counted(1000))
        bench.tell("now")
        only.ended()
        bench.tell("send /2")
        bench.accept().expect("/2")
        bench.says("/latedown failed cancelled", "/2 200")


BIG = 16 * 1024 * 1024


def growth(bench, work):
    """How far the adapter's memory rises above where it was, in bytes."""
    folder = f"/proc/{bench.proc.pid}/"

    def memory(field):
        with open(folder + "status") as status:
            return int(re.search(field + r":\s+(\d+)", status.read())[1]) * 1024

    with open(folder + "clear_refs", "w") as file:
        file.write("5")  # The peak starts again from here.
    before = memory("VmRSS")
    work()
    return memory("VmHWM") - before


def bounded(command):
    """The largest content passes through a small part of its size."""
    with Bench(command) as bench:
        only = bench.one("/1")

        def down(path):
            bench.tell("send " + path)
            only.expect(path, head(BIG) + counted(BIG))
            bench.says(f"{path} 200 {BIG}")

        def up(path):
            bench.tell("send " + path)
            assert only.upload(path)[0] == counted(BIG), "other content"
            only.answer()
            bench.says(path + " 200")

        # No large one comes before, because a runtime may keep the memory of the first for the second.
        rose = [growth(bench, lambda: down(f"/down-{BIG}")), growth(bench, lambda: up(f"/up-{BIG}"))]
        if os.environ.get("SHOW_MEMORY"):
            print("  memory rose by", *(f"{it / 1024:.0f} KiB" for it in rose))
        assert max(rose) < BIG / 4, f"{rose} more bytes of memory"


def promptly(command):
    """Content reaches the caller as it arrives, not with the next bytes."""
    with Bench(command) as bench:
        bench.tell("send /badsink")
        only = bench.accept()
        only.expect("/badsink", head(100_000) + counted(999))
        only.silent()
        only.answer(b"x")
        start = time.monotonic()
        bench.says("/badsink failed local")
        assert time.monotonic() - start < 1, "waited for more bytes"


CASES = [("a connection is used again", reuse), ("the last used connection goes first", newest),
         ("the maximum holds and nobody is forgotten", maximum), ("a full pool gives up in time", full),
         ("a connection idle too long is not used", idle), ("a connection that ended while idle", stale),
         ("a peer that speaks while idle", chatter), ("no request is sent twice", once), ("an idempotent request is sent again if allowed", again), ("what is never sent again", not_again),
         ("a second try that cannot connect", still_sent), ("two tries share the time", shared_time), ("a failure names its reason", reasons),
         ("a retired connection makes room", retired), ("a closing connection keeps its place", closing), ("a closing spare keeps its place", spare),
         ("an origin that cannot be reached", unreachable),
         ("the first to wait goes first", fair), ("a peer that never answers", mute),
         ("a request the client refuses", refused), ("stale connections keep their places", both),
         ("close", close), ("close while a request waits", waiter), ("a storm of requests", storm)]

STREAMS = [("content of every framing in a stream", streams), ("a download keeps its place to the end", held),
           ("a destination that fails", sink), ("content arrives promptly", promptly), ("a source that fails", source),
           ("a source is read only on a good connection", untouched), ("large streams in little memory", bounded)]
STOPPED = ("a download given up in the middle", stopped)

# What only some of the three do. See the table in the specification.
CANCEL = ("a cancelled request gives its place back", cancelled)
UNANSWERED = ("an unanswered connection keeps its place while it closes", unanswered)
THREADS = ("a thousand waiting requests without a thread each", threads)
# This pool opens its own sockets and closes them on one thread, so no test can hold a close open.
HELD = (closing, spare)
OWN = {"async": [THREADS, ("a request the client refuses at once", refused_early), ("a dropped request gives its place back", dropped),
                 ("a timer closes an idle connection", timer), ("a reply in small pieces", pieces),
                 ("large content both ways", large), ("bytes after a reply", extra), ("the end of an idle connection", prompt), ("a caller that answers later", later),
                 ("a caller that waits too long", late), ("a download dropped while its caller waits", left)],
       "csharp": [("a timer closes an idle connection", timer), ("a stream that hides its socket", wrapped), CANCEL, STOPPED, UNANSWERED, THREADS,
                  ("a reply that its caller forgets", forgotten)],
       "blood": [CANCEL, STOPPED], "rattle": [UNANSWERED], "rust": [UNANSWERED]}


def own_cases(name):
    if not name.endswith("-async"):
        return CASES + STREAMS + OWN.get(name.removesuffix("-sslstream"), [])
    return [case for case in CASES if case[1] not in (*HELD, refused)] + STREAMS + OWN["async"]


def failures(command, cases):
    """One line for each case that does not hold."""
    found = []
    for name, case in cases:
        try:
            case(command)
        except (AssertionError, OSError, subprocess.SubprocessError, queue.Empty) as error:
            found.append(f"{name}: {error or type(error).__name__}")
    return found


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    # "rust" is a rustc build of the Rattle checks. It carries no native verdict.
    rust = os.environ.get("RUST_CHECKS", "")
    commands = dict(STREAMING, rust=[rust])
    # The pools that hold no thread for a request.
    commands |= {"rattle-async": [*STREAMING["rattle"], "--async"], "rust-async": [rust, "--async"],
                 "blood-async": [*STREAMING["blood"], "--async"]}
    failed = False
    for name in sys.argv[1:] or [*STREAMING, "rattle-async", "blood-async"]:
        cases = own_cases(name)
        found = failures(commands[name], cases)
        failed |= bool(found)
        print(name, *found, sep="\n  ") if found else print(name, len(cases), "pool cases passed", flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
