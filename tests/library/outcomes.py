"""End connections in every way a server can and compare each reported outcome.

The adapter reports each outcome as a line. A single worker makes the order
exact, so a sentinel request after each case exposes a missing, extra or
wrong report. Run Blood by default or select the Rattle adapter explicitly
with python -m tests.library.outcomes "Native Rattle"."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
from collections import Counter
import queue
import socket
import struct
import subprocess
import sys
import threading

LONG, SHORT = 20000, 300
GET = b"GET %s HTTP/1.1\r\nHost: a\r\n\r\n"
POST = b"POST %s HTTP/1.1\r\nHost: a\r\n"
UP = b"GET %s HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n"
FIXED, CHUNKED = b"Content-Length: 4\r\n", b"Transfer-Encoding: chunked\r\n"
EXPECT = b"Expect: 100-continue\r\n"
ADAPTERS = {
    "Blood": ["tests/library/blood/checks", "--outcomes"],
    "Native Rattle": ["src/rattle/bazel-bin/handler_checks", "--outcomes"],
}


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as probe:
        return probe.getsockname()[1]


class Server:
    def __init__(self, command, workers=1, grace=5000, **short):
        limits = [SHORT if name in short else LONG for name in ("header", "body", "write", "handoff")]
        for _ in range(5):
            self.port = free_port()
            self.child = subprocess.Popen(
                [*command, *map(str, (self.port, workers, grace, 3 * SHORT, *limits))],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
            self.lines, self.seen = queue.Queue(), Counter()
            threading.Thread(target=self.collect, args=(self.child.stdout, self.lines), daemon=True).start()
            # Another process can take the port before the adapter binds it.
            if self.next() == "ready":
                return
            self.__exit__()
        raise RuntimeError("no port to bind")

    @staticmethod
    def collect(pipe, lines):
        for line in pipe:
            lines.put(line.strip())

    def next(self):
        line = self.lines.get(timeout=15)
        self.seen[line] += 1
        return line

    def expect(self, *wanted):
        got = [self.next() for _ in wanted]
        if got != list(wanted):
            raise AssertionError(f"expected {list(wanted)}, got {got}")

    def connect(self, data=b""):
        s = socket.create_connection(("127.0.0.1", self.port), 15)
        s.sendall(data)
        return s

    def tell(self, word):
        self.child.stdin.write(word + "\n")
        self.child.stdin.flush()

    def stop(self, result, *outcomes):
        """Stop, then compare late outcomes in any order and the library's own totals."""
        self.tell("stop")
        late = []
        while (line := self.next()) not in ("stopped Drained", "stopped TimedOut"):
            late.append(line)
        if (line, Counter(late)) != ("stopped " + result, Counter(outcomes)):
            raise AssertionError(f"stop gave {line} with {late}, expected {result} with {list(outcomes)}")
        totals = {}
        for _ in range(10):
            _, name, count = self.lines.get(timeout=15).split()
            totals[name] = int(count)
        if totals != {name: self.seen[name] for name in totals}:
            raise AssertionError(f"counters {totals} disagree with reports {dict(self.seen)}")
        if self.child.wait(15):
            raise AssertionError(f"adapter exited {self.child.returncode}")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait()


def reset(s):
    s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    s.close()


def drain(s):
    with contextlib.suppress(ConnectionError):
        while s.recv(65536):
            pass


def read_head(s):
    data = b""
    while b"\r\n\r\n" not in data:
        part = s.recv(1)
        if not part:
            raise AssertionError(f"closed after {data}")
        data += part
    return data


# Name, input, what the peer does next, expected reports.
ZERO_READ = POST % b"/pull/zero" + FIXED + b"\r\nabcd"
ORDINARY = [
    ("idle EOF", b"", "eof", []),
    ("pipeline", GET % b"/ok" * 2 + b"GET / HTTP/1.0\r\n\r\n", "eof", ["Completed", "Completed", "Rejected"]),
    ("application 503", GET % b"/503", "eof", ["Completed"]),
    ("bad line", b"GET  / HTTP/1.1\r\n\r\n", "eof", ["Rejected"]),
    ("version", b"GET / HTTP/2.0\r\n\r\n", "eof", ["Rejected"]),
    ("partial line", b"GET / HT", "eof", ["Rejected"]),
    ("partial field", b"GET / HTTP/1.1\r\nHo", "eof", ["Rejected"]),
    ("too large", POST % b"/ok" + b"Content-Length: 9\r\n\r\n", "eof", ["Rejected"]),
    ("truncated body", POST % b"/ok" + FIXED + b"\r\nab", "eof", ["Rejected"]),
    ("truncated pull", POST % b"/pull" + FIXED + b"\r\nab", "eof", ["entered", "Rejected"]),
    ("bad pulled chunk", POST % b"/pull" + CHUNKED + b"\r\nx\r\n", "eof", ["entered", "Rejected"]),
    ("large pulled chunk", POST % b"/pull" + CHUNKED + b"\r\n5\r\nabcde\r\n0\r\n\r\n", "eof", ["entered", "Rejected"]),
    ("pull", POST % b"/pull" + FIXED + b"\r\nabcd", "eof", ["entered", "Completed"]),
    ("continue", POST % b"/ok" + FIXED + EXPECT + b"\r\nabcd", "eof", ["Completed"]),
    ("misused read", ZERO_READ, "eof", ["entered", "ApplicationFailed"]),
    ("invalid response", GET % b"/invalid", "eof", ["ApplicationFailed"]),
    ("tunnel without owner", b"CONNECT a:1 HTTP/1.1\r\nHost: a:1\r\n\r\n", "eof", ["ApplicationFailed"]),
    ("wrong destination", b"CONNECT b:1 HTTP/1.1\r\nHost: b:1\r\n\r\n", "eof", ["Rejected"]),
    ("producer fails", GET % b"/stream/fail", "eof", ["ApplicationFailed"]),
    ("producer stops short", GET % b"/stream/short", "eof", ["ApplicationFailed"]),
    ("producer overruns", GET % b"/stream/over", "eof", ["ApplicationFailed"]),
    ("upgrade", UP % b"/up/ok", "eof", ["Completed"]),
    ("upgrade reads to EOF", UP % b"/up/read" + b"ab", "eof", ["Completed"]),
    ("upgrade fails", UP % b"/up/fail", "eof", ["ApplicationFailed"]),
    ("upgrade declined", UP % b"/ok", "eof", ["Completed"]),
    ("reset idle", b"", "reset", []),
    ("reset in head", b"GET / HTTP/1.1\r\n", "pause reset", ["TransportFailed"]),
    ("reset in body", POST % b"/ok" + FIXED + EXPECT + b"\r\n", "head reset", ["TransportFailed"]),
    ("reset in pull", POST % b"/pull" + FIXED + EXPECT + b"\r\n", "head entered reset", ["TransportFailed"]),
    ("reset in response", GET % b"/stream/endless", "head reset", ["TransportFailed"]),
    ("reset, producer claims success", GET % b"/stream/ignore", "head reset", ["TransportFailed"]),
    ("reset in upgrade", UP % b"/up/read", "head reset", ["TransportFailed"]),
    ("reset, upgrade claims success", UP % b"/up/ignore", "head reset", ["TransportFailed"]),
    ("reset in upgrade write", UP % b"/up/write", "head reset", ["TransportFailed"]),
]

# Only the named deadline is short. The rest cannot fire.
DEADLINES = {
    "header": [
        ("idle timeout", b"", "hold", []),
        ("idle after a reply", GET % b"/ok", "hold", ["Completed"]),
        ("partial line", b"GET / HT", "hold", ["HeaderTimeout"]),
        ("partial field", b"GET / HTTP/1.1\r\n", "hold", ["HeaderTimeout"]),
        ("partial second head", GET % b"/ok" + b"G", "hold", ["Completed", "HeaderTimeout"]),
    ],
    "body": [
        ("body", POST % b"/ok" + FIXED + b"\r\nab", "hold", ["BodyTimeout"]),
        ("continued body", POST % b"/ok" + FIXED + EXPECT + b"\r\n", "hold", ["BodyTimeout"]),
        ("pulled body", POST % b"/pull" + FIXED + b"\r\nab", "hold", ["entered", "BodyTimeout"]),
        ("body after a reply", GET % b"/ok" + POST % b"/ok" + CHUNKED + b"\r\n1", "hold", ["Completed", "BodyTimeout"]),
    ],
    "write": [
        ("peer stops reading", GET % b"/stream/endless", "stall", ["ResponseTimeout"]),
        ("producer ends late", GET % b"/stream/late", "hold", ["ResponseTimeout"]),
        ("producer fails late", GET % b"/stream/late-fail", "hold", ["ResponseTimeout"]),
    ],
    "handoff": [
        ("waiting read", UP % b"/up/read", "hold", ["HandoffTimeout"]),
        ("read failure ignored", UP % b"/up/ignore", "hold", ["HandoffTimeout"]),
        ("peer stops reading", UP % b"/up/write", "stall", ["HandoffTimeout"]),
        ("callback ends late", UP % b"/up/late", "hold", ["HandoffTimeout"]),
        ("callback fails late", UP % b"/up/late-fail", "hold", ["HandoffTimeout"]),
    ],
}


def run(server, name, data, action, wanted):
    try:
        s = server.connect(data)
        steps = action.split()
        for step in steps[:-1]:
            if step == "head":
                read_head(s)
            elif step == "entered":
                server.expect("entered")
            else:
                # Let the worker take these bytes. A reset can discard them.
                threading.Event().wait(0.3)
        if steps[-1] == "reset":
            reset(s)
        elif steps[-1] == "eof":
            s.shutdown(socket.SHUT_WR)
            drain(s)
            s.close()
        elif steps[-1] == "hold":
            drain(s)
            s.close()
        server.expect(*wanted)
        if steps[-1] == "stall":
            s.close()
        with server.connect(GET % b"/ok") as sentinel:
            read_head(sentinel)
            server.expect("Completed")
    except (AssertionError, OSError, queue.Empty) as e:
        raise AssertionError(f"{name}: {e!r}") from e


def group(command, cases, **short):
    with Server(command, **short) as server:
        for case in cases:
            run(server, *case)
        server.stop("Drained")
    return len(cases)


def overload(command):
    with Server(command, workers=2) as server:
        held = server.connect(POST % b"/hold" + FIXED + b"\r\nabcd")
        server.expect("entered")
        with server.connect(POST % b"/ok" + FIXED + b"\r\n") as refused:
            assert b" 503 " in read_head(refused)
            server.expect("Overloaded")
        server.tell("release")
        read_head(held)
        server.expect("Completed")
        held.close()
        server.stop("Drained")
    return 1


def stopping(command, expire):
    """Idle peers never count. A partial head ends at once. Grace ends the rest."""
    with Server(command, workers=5, grace=SHORT if expire else 5000) as server:
        idle = server.connect()
        partial = server.connect(GET % b"/ok" + b"GET / HT")
        read_head(partial)
        server.expect("Completed")
        open_peers, late = [idle, partial], ["Cancelled"]
        if expire:
            open_peers.append(server.connect(GET % b"/hold"))
            server.expect("entered")
            pull = server.connect(POST % b"/pull" + FIXED + b"\r\n")
            server.expect("entered")
            body = server.connect(POST % b"/ok" + b"Content-Length: 1\r\n" + EXPECT + b"\r\n")
            read_head(body)
            open_peers += [pull, body]
            late += ["Cancelled"] * 3
        # The bytes of a partial head arrive without any reply to wait for.
        threading.Event().wait(0.3)
        server.stop("TimedOut" if expire else "Drained", *late)
        for s in open_peers:
            s.close()
    return 1


def check(command, *, rattle=False):
    ordinary, buffered = ORDINARY, command
    if rattle:
        # Rattle selects the reader once per listener. Only the buffered
        # listener can hold the reservation needed to exercise overload.
        buffered = [command[0], "--outcomes-buffered"]
        # Blood rejects Read(0). Rattle's Read accepts an empty destination
        # and leaves the upload available for the adapter's subsequent drain.
        ordinary = [("empty destination", data, action, ["entered", "Completed"])
                    if data == ZERO_READ else (name, data, action, wanted)
                    for name, data, action, wanted in ORDINARY]
    jobs = [lambda: group(command, ordinary), lambda: overload(buffered),
            lambda: stopping(command, False), lambda: stopping(command, True)]
    jobs += [lambda n=name, c=cases: group(command, c, **{n: True}) for name, cases in DEADLINES.items()]
    with ThreadPoolExecutor(len(jobs)) as pool:
        return sum(f.result() for f in [pool.submit(job) for job in jobs])


if __name__ == "__main__":
    for language in sys.argv[1:] or ("Blood",):
        count = check(ADAPTERS[language], rattle=language == "Native Rattle")
        print(language, count, "outcome schedules passed", flush=True)
