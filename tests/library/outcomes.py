"""End connections in every way a server can and compare each reported outcome.

The adapter reports each outcome as a line. A single worker makes the order
exact, so a sentinel request after each case exposes a missing, extra or
wrong report. Run Blood by default or select the Rattle adapter explicitly
with python -m tests.library.outcomes "Native Rattle" or --rattle PATH."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
import itertools
from collections import Counter
import queue
import socket
import struct
import subprocess
import threading
import time

LONG, SHORT = 20000, 300
MEMORY = 1 << 26
GET = b"GET %s HTTP/1.1\r\nHost: a\r\n\r\n"
POST = b"POST %s HTTP/1.1\r\nHost: a\r\n"
UP = b"GET %s HTTP/1.1\r\nHost: a\r\nConnection: Upgrade\r\nUpgrade: fixture/1\r\n\r\n"
FIXED, CHUNKED = b"Content-Length: 4\r\n", b"Transfer-Encoding: chunked\r\n"
EXPECT = b"Expect: 100-continue\r\n"
OUTCOMES = (
    "Completed", "Rejected", "Overloaded", "ApplicationFailed", "TransportFailed",
    "Cancelled", "HeaderTimeout", "BodyTimeout", "ResponseTimeout", "HandoffTimeout",
)
ADAPTERS = {
    "Blood": ["tests/library/blood/checks", "--outcomes"],
    "Native Rattle": ["src/rattle/bazel-bin/handler_checks", "--outcomes"],
}


def free_port():
    with socket.create_server(("127.0.0.1", 0)) as probe:
        return probe.getsockname()[1]


class Server:
    def __init__(self, command, workers=1, grace=5000, *, header_ms=None, write_ms=None, diagnostics=None, memory=4, listener=False, **short):
        limits = [SHORT if name in short else LONG for name in ("header", "body", "write", "handoff")]
        if header_ms is not None:
            limits[0] = header_ms
        if write_ms is not None:
            limits[2] = write_ms
        self.header_ms = limits[0]
        self.listener = listener
        for _ in range(5):
            self.port = free_port()
            self.child = subprocess.Popen(
                [*command, *map(str, (self.port, workers, grace, 3 * SHORT, *limits, memory)),
                 *(["listener"] if listener else [])],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=diagnostics, text=True, bufsize=1)
            self.lines, self.seen = queue.Queue(), Counter()
            threading.Thread(target=self.collect, args=(self.child.stdout, self.lines), daemon=True).start()
            # Another process can take the port before the adapter binds it.
            try:
                status = self.next()
            except (queue.Empty, AssertionError):
                self.__exit__()
                raise
            if status == "ready":
                return
            self.__exit__()
            if status != "unbound":
                raise AssertionError(f"unexpected startup line {status!r}")
        raise RuntimeError("no port to bind")

    @staticmethod
    def collect(pipe, lines):
        for line in pipe:
            lines.put(line.rstrip("\n"))
        lines.put(None)

    def next(self):
        line = self.lines.get(timeout=15)
        if line is None:
            raise AssertionError("unexpected adapter EOF")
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

    def sentinel(self):
        # #100. A successful connect says nothing about when the GET
        # arrived relative to the worker's deadline. Keep the client
        # timeline on failure without retrying or moving the deadline.
        start = time.monotonic_ns()
        times = []
        try:
            with socket.create_connection(("127.0.0.1", self.port), 15) as peer:
                times.append(("connected", time.monotonic_ns()))
                peer.sendall(GET % b"/ok")
                times.append(("sent", time.monotonic_ns()))
                read_ok(peer)
                times.append(("reply", time.monotonic_ns()))
                self.expect("Completed")
        except (AssertionError, OSError, queue.Empty) as error:
            times.append(("failed", time.monotonic_ns()))
            trace = ", ".join(f"{event} +{(at - start) / 1e6:.2f} ms" for event, at in times)
            raise AssertionError(f"follow-up GET ({self.header_ms} ms head budget, {trace}) {error!r}") from error

    def tell(self, word):
        self.child.stdin.write(word + "\n")
        self.child.stdin.flush()

    def stop(self, result, *outcomes):
        """Stop, then compare late outcomes in any order and the library's own totals."""
        self.tell("stop")
        self.wait_stopped(result, *outcomes)

    def wait_stopped(self, result, *outcomes):
        """Validate a stop already sent. A second write races adapter exit (#339)."""
        late = []
        while (line := self.next()) not in ("stopped Drained", "stopped TimedOut"):
            late.append(line)
        if (line, Counter(late)) != ("stopped " + result, Counter(outcomes)):
            raise AssertionError(f"stop gave {line} with {late}, expected {result} with {list(outcomes)}")
        # Require every bucket exactly once, including zeros. Never let the
        # adapter choose the set of counters against which we check it.
        expected = Counter(f"total {name} {self.seen[name]}" for name in OUTCOMES)
        totals = Counter(self.next() for _ in OUTCOMES)
        if totals != expected:
            raise AssertionError(f"missing {expected - totals}, unexpected {totals - expected}")
        if self.listener:
            self.counts = listener_counts(self.next(), result)
        if (extra := self.lines.get(timeout=15)) is not None:
            raise AssertionError(f"unexpected report after totals: {extra!r}")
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


def read_head(s, status=200):
    data = b""
    while b"\r\n\r\n" not in data:
        part = s.recv(1)
        if not part:
            raise AssertionError(f"closed after {data}")
        data += part
    if not data.startswith(f"HTTP/1.1 {status} ".encode()):
        raise AssertionError(f"expected HTTP {status}, got {data!r}")


def read_ok(s):
    read_head(s)
    if s.recv(1) + s.recv(1) != b"ok":
        raise AssertionError("incomplete fixture reply")


# Name, input, what the peer does next, expected reports.
# Numeric steps wait for that status before proceeding.
ZERO_READ = POST % b"/pull/zero" + FIXED + b"\r\nabcd"
EMPTY_PIECE = "empty piece", GET % b"/pieces/empty", "200 eof", ["ApplicationFailed"]
ORDINARY = [
    ("idle EOF", b"", "eof", []),
    ("pipeline", GET % b"/ok" * 2 + b"GET / HTTP/1.1\r\n\r\n", "eof", ["Completed", "Completed", "Rejected"]),
    ("application 503", GET % b"/503", "503 eof", ["Completed"]),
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
    ("received", POST % b"/receive" + FIXED + b"\r\nabcd" + GET % b"/ok", "eof", ["Completed", "Completed"]),
    ("truncated receive", POST % b"/receive" + FIXED + b"\r\nab", "eof", ["Rejected"]),
    ("bad received chunk", POST % b"/receive" + CHUNKED + b"\r\n2\r\nab\r\nx\r\n", "eof", ["Rejected"]),
    ("large received chunk", POST % b"/receive" + CHUNKED + b"\r\n5\r\nabcde\r\n0\r\n\r\n", "eof", ["Rejected"]),
    ("continue", POST % b"/ok" + FIXED + EXPECT + b"\r\nabcd", "eof", ["Completed"]),
    ("misused read", ZERO_READ, "eof", ["entered", "ApplicationFailed"]),
    ("invalid response", GET % b"/invalid", "eof", ["ApplicationFailed"]),
    ("tunnel without owner", b"CONNECT a:1 HTTP/1.1\r\nHost: a:1\r\n\r\n", "eof", ["ApplicationFailed"]),
    ("wrong destination", b"CONNECT b:1 HTTP/1.1\r\nHost: b:1\r\n\r\n", "eof", ["Rejected"]),
    ("producer fails", GET % b"/stream/fail", "eof", ["ApplicationFailed"]),
    ("producer stops short", GET % b"/stream/short", "eof", ["ApplicationFailed"]),
    ("producer overruns", GET % b"/stream/over", "eof", ["ApplicationFailed"]),
    ("reply in pieces", GET % b"/pieces/large" + GET % b"/ok", "200 eof", ["Completed", "Completed"]),
    ("first piece fails", GET % b"/pieces/first", "500 eof", ["ApplicationFailed"]),
    ("second piece fails", GET % b"/pieces/fail", "200 eof", ["ApplicationFailed"]),
    EMPTY_PIECE,
    ("upgrade", UP % b"/up/ok", "eof", ["Completed"]),
    ("upgrade reads to EOF", UP % b"/up/read" + b"ab", "eof", ["Completed"]),
    ("upgrade fails", UP % b"/up/fail", "eof", ["ApplicationFailed"]),
    ("upgrade declined", UP % b"/ok", "eof", ["Completed"]),
    ("reset idle", b"", "reset", []),
    ("reset in head", b"GET / HTTP/1.1\r\n", "pause reset", ["TransportFailed"]),
    ("reset in body", POST % b"/ok" + FIXED + EXPECT + b"\r\n", "100 reset", ["TransportFailed"]),
    ("reset in pull", POST % b"/pull" + FIXED + EXPECT + b"\r\n", "100 entered reset", ["TransportFailed"]),
    ("reset in receive", POST % b"/receive" + FIXED + EXPECT + b"\r\nab", "100 pause reset", ["TransportFailed"]),
    ("reset in response", GET % b"/stream/endless", "200 reset", ["TransportFailed"]),
    ("reset between pieces", GET % b"/pieces/endless", "200 reset", ["TransportFailed"]),
    ("reset, producer claims success", GET % b"/stream/ignore", "200 reset", ["TransportFailed"]),
    ("reset in upgrade", UP % b"/up/read", "101 reset", ["TransportFailed"]),
    ("reset, upgrade claims success", UP % b"/up/ignore", "101 reset", ["TransportFailed"]),
    ("reset in upgrade write", UP % b"/up/write", "101 reset", ["TransportFailed"]),
]

# Exercise exactly when a new attempt begins and when the previous one
# ends, including bytes already in the read buffer at the point of reuse.
TRAILER = POST % b"/ok" + CHUNKED + b"Trailer: X-End\r\n\r\n1\r\na\r\n0\r\nX-End: ok\r\n"
RATTLE = [
    ("first byte", b"G", "eof", ["Rejected"]),
    ("pending CR", b"GET / HTTP/1.1\r", "eof", ["Rejected"]),
    ("first byte after reply", GET % b"/ok" + b"G", "eof", ["Completed", "Rejected"]),
    ("idle reset after reply", GET % b"/ok", "reply reset", []),
    ("bad chunk", POST % b"/ok" + CHUNKED + b"\r\nx\r\n", "eof", ["Rejected"]),
    ("large chunk", POST % b"/ok" + CHUNKED + b"\r\n5\r\nabcde\r\n0\r\n\r\n", "eof", ["Rejected"]),
    ("truncated trailer", TRAILER, "eof", ["Rejected"]),
    ("pipeline after trailer", TRAILER + b"\r\n" + GET % b"/ok", "eof", ["Completed", "Completed"]),
]

def prompt_report(command):
    """The only worker reports an expired head at once, not after the close (#291)."""
    late = []
    for _ in range(5):
        with Server(command, header_ms=SHORT) as server, server.connect(b"GET / HT") as peer:
            assert peer.recv(1) == b""
            ended = time.monotonic()
            server.expect("HeaderTimeout")
            late.append(time.monotonic() - ended)
    # The best of five, so that a busy machine does not matter. The peer keeps
    # its side open, so a report that waits for the close takes 100 ms.
    assert min(late) < .05, f"the report came {min(late) * 1000:.0f} ms after the close"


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
        ("received body", POST % b"/receive" + FIXED + b"\r\nab", "hold", ["BodyTimeout"]),
        ("body after a reply", GET % b"/ok" + POST % b"/ok" + CHUNKED + b"\r\n1", "hold", ["Completed", "BodyTimeout"]),
    ],
    "write": [
        ("peer stops reading", GET % b"/stream/endless", "stall", ["ResponseTimeout"]),
        ("large reply unread", GET % b"/large", "stall", ["ResponseTimeout"]),
        ("pieces unread", GET % b"/pieces/endless", "stall", ["ResponseTimeout"]),
        ("pieces without end", GET % b"/pieces/endless", "hold", ["ResponseTimeout"]),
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
            if step.isdecimal():
                read_head(s, int(step))
            elif step == "reply":
                read_ok(s)
                server.expect("Completed")
            elif step == "entered":
                server.expect("entered")
            elif step == "pause":
                # Let the worker take these bytes. A reset can discard them.
                threading.Event().wait(0.3)
            else:
                raise ValueError(step)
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
        server.sentinel()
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
            read_head(refused, 503)
            server.expect("Overloaded")
        server.tell("release")
        read_ok(held)
        server.expect("Completed")
        held.close()
        server.stop("Drained")
    return 1


def stopping(command, expire, *, buffered=False):
    """Idle peers never count. A partial head ends at once. Grace ends the rest."""
    with Server(command, workers=6, grace=SHORT if expire else 5000) as server:
        fresh = server.connect()
        # Also leave a known accepted connection idle between requests.
        idle = server.connect(GET % b"/ok")
        read_ok(idle)
        server.expect("Completed")
        partial = server.connect(GET % b"/ok" + b"GET / HT")
        read_ok(partial)
        server.expect("Completed")
        active = [partial]
        if expire:
            active.append(server.connect(GET % b"/hold"))
            server.expect("entered")
            if not buffered:
                active.append(server.connect(POST % b"/pull" + FIXED + b"\r\n"))
                server.expect("entered")
            body = server.connect(POST % b"/ok" + b"Content-Length: 1\r\n" + EXPECT + b"\r\n")
            read_head(body, 100)
            active.append(body)
        # The bytes of a partial head arrive without any reply to wait for.
        threading.Event().wait(0.3)
        server.stop("TimedOut" if expire else "Drained", *(["Cancelled"] * len(active)))
        for s in (fresh, idle, *active):
            s.close()
    return 1


def stopping_upgrade(command):
    # Both responses close with 500. Only the valid decision was prevented
    # by shutdown. An owner callback would produce an extra control event.
    for path, outcome in ((b"/up/stop", "Cancelled"), (b"/up/stop-invalid", "ApplicationFailed")):
        with Server(command) as server, server.connect(UP % path) as peer:
            server.expect("entered")
            server.stop("Drained", outcome)
            read_head(peer, 500)
            if peer.recv(1):
                raise AssertionError("unexpected bytes after declined Upgrade")
    return 2


def stopping_upload(command, path=b"/ok"):
    """An upload that waited for its client when the stop came may still finish (#291)."""
    with Server(command) as server, server.connect(POST % path + FIXED + EXPECT + b"\r\nab") as peer:
        read_head(peer, 100)
        threading.Event().wait(0.3)
        server.tell("stop")
        threading.Event().wait(0.3)
        # It waits again, now with the stop under way.
        peer.sendall(b"c")
        threading.Event().wait(0.3)
        peer.sendall(b"d")
        read_ok(peer)
        server.wait_stopped("Drained", "Completed")
    return 1


def stopping_reply(command):
    """A reply that waits for its reader keeps the grace period, and then is cancelled (#291)."""
    for expire, path in itertools.product((False, True), (b"/large", b"/pieces/large")):
        # Only a reply that fits in the memory limit leaves its worker.
        with Server(command, grace=SHORT if expire else 5000, memory=MEMORY) as server, server.connect(GET % path) as peer:
            threading.Event().wait(0.3)
            server.tell("stop")
            threading.Event().wait(0.3)
            if not expire:
                read_head(peer)
                piece = b"10000\r\n%s\r\n" % (b"x" * 65536)
                whole = piece * 128 + b"0\r\n\r\n" if path == b"/pieces/large" else b"x" * (8 << 20)
                with peer.makefile("rb") as reader:
                    if reader.read() != whole:
                        raise AssertionError("the reply is not whole")
            server.wait_stopped(*(("TimedOut", "Cancelled") if expire else ("Drained", "Completed")))
    return 4


def unread_reply(command):
    """The write deadline holds while the only worker serves others (#291)."""
    with Server(command, memory=MEMORY, write=True) as server, server.connect(GET % b"/large") as peer:
        threading.Event().wait(0.1)
        server.sentinel()
        server.expect("ResponseTimeout")
        server.sentinel()
        server.stop("Drained")
    return 1


def late_upload(command):
    """A body that came in time is served, however long it waits for the only worker (#291)."""
    with Server(command, body=True) as server, server.connect(POST % b"/ok" + FIXED + EXPECT + b"\r\n") as peer:
        read_head(peer, 100)
        peer.sendall(b"ab")
        # This is entered once the upload has let go of the worker.
        with server.connect(GET % b"/hold") as other:
            server.expect("entered")
            peer.sendall(b"cd")
            threading.Event().wait(2 * SHORT / 1000)
            server.tell("release")
            read_ok(other)
            read_ok(peer)
            server.expect("Completed", "Completed")
        server.stop("Drained")
    return 1


def check_mode(command, *, rattle=False, buffered=False):
    ordinary, deadlines = ORDINARY, DEADLINES
    if rattle:
        # Blood rejects Read(0). Rattle's Read accepts an empty destination
        # and leaves the upload available for the adapter's subsequent drain.
        ordinary = [("empty destination", data, action, ["entered", "Completed"])
                    if data == ZERO_READ else (name, data, action, wanted)
                    for name, data, action, wanted in ORDINARY] + RATTLE
        deadlines = {name: cases.copy() for name, cases in DEADLINES.items()}
        deadlines["header"] += [("first byte", b"G", "hold", ["HeaderTimeout"])]
        deadlines["body"] += [("unfinished trailer", TRAILER, "hold", ["BodyTimeout"])]
    if buffered:
        # No reader callback to enter on a buffered listener.
        def without_pull(cases):
            return [case for case in cases if b"POST /pull" not in case[1] and b"POST /receive" not in case[1]]

        ordinary = without_pull(ordinary)
        deadlines = {name: without_pull(cases) for name, cases in deadlines.items()}
    jobs = [lambda: group(command, ordinary), lambda: stopping(command, False),
            lambda: stopping(command, True, buffered=buffered), lambda: stopping_reply(command),
            lambda: unread_reply(command)]
    if rattle:
        jobs.append(lambda: stopping_upgrade(command))
    if not buffered:
        jobs.append(lambda: stopping_upload(command, b"/receive"))
    if not rattle or buffered:
        # Only a buffered upload holds the reservation needed for overload.
        jobs += [lambda: overload(command), lambda: stopping_upload(command), lambda: late_upload(command)]
    jobs += [lambda n=name, c=cases: group(command, c, **{n: True}) for name, cases in deadlines.items()]
    with ThreadPoolExecutor(len(jobs)) as pool:
        futures = [pool.submit(job) for job in jobs]
        try:
            return sum(f.result() for f in futures)
        except (AssertionError, OSError, queue.Empty) as e:
            raise AssertionError(f"{command}: {e}") from e


def listener_counts(line, result):
    words = line.split()
    if len(words) != 4 or words[0] != "listener":
        raise AssertionError(f"invalid listener report {line!r}")
    counts = tuple(map(int, words[1:]))
    expected = tuple(int(name == result) for name in ("Drained", "TimedOut", "Failed"))
    if counts != expected:
        raise AssertionError(f"{result} gave {counts}, expected {expected}")
    return counts


def listener_trace(command, language):
    """Measure a startup failure, a failed handler and an expired grace period."""
    def mark(name, counts, exchanges, tick):
        print(f"  {name}({', '.join(map(str, (*counts, exchanges)))}) {tick}")

    print(f'trace "{language} listener results"')
    print("  from scenario 1 seed 0")
    print("  expect holds")
    # Hold the port through process exit. A successful bind is a test failure.
    with socket.create_server(("127.0.0.1", 0)) as owner:
        args = (owner.getsockname()[1], 1, LONG, 3 * SHORT, LONG, LONG, LONG, LONG, MEMORY)
        done = subprocess.run([*command, *map(str, args), "listener"], input="stop\n",
                              capture_output=True, text=True, timeout=15, check=True)
        lines = done.stdout.splitlines()
        if len(lines) != 2 or lines[0] != "unbound":
            raise AssertionError(f"expected bind failure, got {lines!r}")
        mark("bind_error", listener_counts(lines[1], "Failed"), 0, 1)

    with Server(command, listener=True) as server:
        run(server, "invalid response", GET % b"/invalid", "eof", ["ApplicationFailed"])
        server.stop("Drained")
        mark("drain", server.counts, server.seen["ApplicationFailed"], 2)

    with Server(command, listener=True, grace=SHORT) as server, server.connect(GET % b"/hold") as peer:
        server.expect("entered")
        server.stop("TimedOut", "Cancelled")
        if peer.recv(1):
            raise AssertionError("held handler sent a reply after expiry")
        mark("expired", server.counts, server.seen["Cancelled"], 3)


def check(command, *, rattle=False):
    prompt_report(command)
    count = check_mode(command, rattle=rattle)
    if rattle:
        count += check_mode([command[0], "--outcomes-buffered"], rattle=True, buffered=True)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("languages", nargs="*", help="Blood or 'Native Rattle' (default Blood)")
    parser.add_argument("--rattle", metavar="PATH", help="run both modes of this Rattle adapter")
    parser.add_argument("--listener-trace", action="store_true", help="emit listener results for Vigil (also supports .NET 11)")
    parser.add_argument("--adapter", nargs=argparse.REMAINDER,
                        help="external listener adapter and fixed arguments, given last")
    args = parser.parse_args()
    if args.adapter is not None:
        if not args.adapter or args.languages or args.rattle:
            parser.error("use --adapter with one command instead of a language or --rattle")
        listener_trace(args.adapter, "External")
        raise SystemExit(0)
    languages = args.languages or ["Native Rattle" if args.rattle else "Blood"]
    if args.rattle and "Native Rattle" not in languages:
        parser.error("--rattle requires selecting Native Rattle")
    adapters = ADAPTERS.copy()
    if args.listener_trace:
        adapters[".NET 11"] = ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll", "--outcomes"]
    if any(name not in adapters for name in languages):
        parser.error(f"select from {list(adapters)}")
    for language in languages:
        command = adapters[language]
        if language == "Native Rattle" and args.rattle:
            command = [args.rattle, "--outcomes"]
        if args.listener_trace:
            listener_trace(command, language)
            continue
        count = check(command, rattle=language == "Native Rattle")
        print(language, count, "outcome schedules passed", flush=True)
