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
        match = re.fullmatch(rb"(GET|POST) (/\S*) HTTP/1\.1", head.split(b"\r\n")[0])
        assert match, f"sent {head!r}"
        size = 2 if match[1] == b"POST" else 0
        while len(self.data) < size:
            part = self.peer.recv(4096)
            assert part, "closed in the middle of the content"
            self.data += part
        assert self.data[:size] == b"ok"[:size], f"content {self.data[:size]!r}"
        self.data = self.data[size:]
        path = match[2].decode()
        self.seen[path] += 1
        return path

    def answer(self, reply=OK):
        self.peer.sendall(reply)

    def expect(self, path, reply=OK):
        actual = self.request()
        assert actual == path, f"got {actual}, expected {path}"
        self.answer(reply)

    def ended(self):
        """The client closes, and sends nothing first."""
        try:
            rest = self.peer.recv(100)
        except ConnectionResetError:
            rest = b""
        except TimeoutError:
            raise AssertionError("the client left the connection open") from None
        assert not self.data + rest, f"sent {self.data + rest!r}"

    def silent(self):
        assert not self.data and not select.select([self.peer], [], [], QUIET)[0], "sent or closed too soon"


class Bench:
    """A pool in the adapter, and the origin that it talks to."""

    def __init__(self, command, most=1, idle=60000, wait=5000, extra=()):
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
                assert not twice, f"sent twice: {twice}"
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
        assert sorted(map(str, actual)) == sorted(lines), f"said {actual}, expected {lines}"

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
                bench.says("/1 failed")
                bench.nobody()
                bench.one("/2")


def retired(command):
    """A connection that its client will not use again leaves the pool, and a waiting request gets its place."""
    for reply, said in ((OK.replace(b"\r\n\r\n", b"\r\nConnection: close\r\n\r\n"), "/1 200"),
                        (OK.replace(b"/1.1", b"/1.0"), "/1 200"),
                        (OK.replace(b": 2", b": 2x"), "/1 failed")):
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
            bench.says("/2 200", "/3 200", *[first + (" 200" if why == "retired" else " failed")] * now)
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
        bench.says("/1 failed")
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
            bench.says("/1 failed")
            connection.ended()
            bench.nobody()
            bench.one("/2")


def refused(command):
    """The client refuses a bad target before a byte, on a new connection and on a used one."""
    with Bench(command) as bench:
        bench.tell("send /a#b")
        new = bench.accept()
        bench.says("/a#b failed")
        new.peer.close()
        time.sleep(0.05)
        bench.tell("send /1")
        used = bench.accept()
        used.expect("/1")
        bench.says("/1 200")
        bench.tell("send /a#b")
        bench.says("/a#b failed")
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
        bench.says("/3 cancelled")
        only.ended()
        bench.one("/4")


def refused_early(command):
    """The client refuses a bad target at once. It takes no connection and leaves the pool as it was."""
    with Bench(command) as bench:
        bench.tell("send /a#b")
        bench.says("/a#b failed")
        bench.nobody()
        used = bench.one("/1")
        bench.tell("send /a#b")
        bench.says("/a#b failed")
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
        only.answer()
        bench.says("/1 200")
        only.silent()
        bench.tell("drop /3")
        assert only.request() == "/3"
        bench.tell("now")
        bench.says("/3 cancelled")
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
        while only.peer.recv(65536):  # What was on its way, and then the end.
            pass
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


CASES = [("a connection is used again", reuse), ("the last used connection goes first", newest),
         ("the maximum holds and nobody is forgotten", maximum), ("a full pool gives up in time", full),
         ("a connection idle too long is not used", idle), ("a connection that ended while idle", stale),
         ("a peer that speaks while idle", chatter), ("no request is sent twice", once),
         ("a retired connection makes room", retired), ("a closing connection keeps its place", closing), ("a closing spare keeps its place", spare),
         ("an origin that cannot be reached", unreachable),
         ("the first to wait goes first", fair), ("a peer that never answers", mute),
         ("a request the client refuses", refused), ("stale connections keep their places", both),
         ("close", close), ("close while a request waits", waiter), ("a storm of requests", storm)]

# What only some of the three do. See the table in the specification.
CANCEL = ("a cancelled request gives its place back", cancelled)
UNANSWERED = ("an unanswered connection keeps its place while it closes", unanswered)
THREADS = ("a thousand waiting requests without a thread each", threads)
# This pool opens its own sockets and closes them on one thread, so no test can hold a close open.
HELD = (closing, spare)
OWN = {"async": [THREADS, ("a request the client refuses at once", refused_early), ("a dropped request gives its place back", dropped),
                 ("a timer closes an idle connection", timer), ("a reply in small pieces", pieces),
                 ("large content both ways", large), ("bytes after a reply", extra), ("the end of an idle connection", prompt)],
       "csharp": [("a timer closes an idle connection", timer), ("a stream that hides its socket", wrapped), CANCEL, UNANSWERED, THREADS],
       "blood": [CANCEL], "rattle": [UNANSWERED], "rust": [UNANSWERED]}


def own_cases(name):
    if not name.endswith("-async"):
        return CASES + OWN.get(name, [])
    return [case for case in CASES if case[1] not in (*HELD, refused)] + OWN["async"]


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
