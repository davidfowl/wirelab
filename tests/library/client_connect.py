"""Check how the public clients connect by host name (spec/CLIENT-CONNECT.md).

A name that ends in -async, and csharp-pool, connects through a pool, so each connection carries
one request, and the peer answers with its own address.

The adapter's resolver answers what the test says, so no case needs a network. It prints each
address that it is about to try. All peers are on loopback. One that never answers is a listener
whose queue is full, because Linux then drops the next SYN."""
from collections import Counter
import os
from pathlib import Path
import queue
import random
import socket
import subprocess
import sys
import threading
import time

from tests.library.clients import STREAMING

TIMEOUT = 10
LIMIT, DELAY = 1500, 300  # Milliseconds for one connection, and for one address alone.
SLACK = 0.6
VECTORS = Path(__file__).with_name("addresses.txt")


class Bench:
    """An adapter that connects to one name, and peers on one port of several loopback addresses."""

    def __init__(self, command, listening=(), silent=(), host="origin.test", rule="all"):
        self.held, self.listeners, self.lines = [], {}, queue.Queue()
        self.visits, self.go = Counter(), threading.Event()
        # Blood's rule is data and cannot say what it refused.
        self.quiet = "blood" in command[0]
        silence = {}
        while True:
            # Below the ports that the kernel gives to clients, so nobody takes it on one address only.
            self.port = random.randrange(20000, 32000)
            try:
                for number in listening:
                    self.listeners[number] = socket.create_server((f"127.0.0.{number}", self.port))
                for number in silent:
                    silence[number] = socket.create_server((f"127.0.0.{number}", self.port), backlog=0)
                break
            except OSError:
                for it in (*self.listeners.values(), *silence.values()):
                    it.close()
        for number in listening:
            threading.Thread(target=self.serve, args=(number,), daemon=True).start()
        for number, full in silence.items():
            self.held.append(full)
            for _ in range(4):
                extra = socket.socket()
                extra.setblocking(False)
                extra.connect_ex((f"127.0.0.{number}", self.port))
                self.held.append(extra)
        time.sleep(0.05 if silent else 0)
        args = map(str, (host, self.port, LIMIT, DELAY, rule))
        mode = [] if command[-1] == "--pool-connect" else ["--connect"]
        self.proc = subprocess.Popen([*command, *mode, *args], text=True, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=self.collect, daemon=True).start()

    def serve(self, number):
        listener = self.listeners[number]
        while True:
            try:
                peer = listener.accept()[0]
            except OSError:
                return
            self.visits[number] += 1
            threading.Thread(target=self.answer, args=(peer, f"127.0.0.{number}"), daemon=True).start()

    def answer(self, peer, name):
        with peer:
            try:
                head = peer.recv(4096)
                if head.startswith(b"GET /slow"):
                    self.go.wait(TIMEOUT)
                if head:
                    peer.sendall(f"HTTP/1.1 200 OK\r\nContent-Length: {len(name)}\r\nConnection: close\r\n\r\n{name}".encode())
            except OSError:
                pass

    def collect(self):
        for line in self.proc.stdout:
            self.lines.put(line.strip())
        self.lines.put(None)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.proc.kill()
        self.proc.wait()
        for it in self.listeners.values():
            it.shutdown(socket.SHUT_RDWR)
        for it in (*self.held, *self.listeners.values()):
            it.close()

    def tell(self, line):
        self.proc.stdin.write(line + "\n")
        self.proc.stdin.flush()

    def open(self, answer=None):
        """Open one connection. Returns what was said and how long it took."""
        if answer is not None:
            self.tell("answer " + answer)
        start = time.monotonic()
        self.tell("open")
        said = []
        while not said or said[-1].split()[0] in ("asked", "try", "deny"):
            line = self.lines.get(timeout=TIMEOUT)
            assert line is not None, f"the adapter ended after {said}"
            said.append(line)
        return said, time.monotonic() - start

    def expect(self, answer, *said):
        actual, took = self.open(answer)
        expected = [line for line in said if not (self.quiet and line.startswith("deny"))]
        assert actual == expected, f"said {actual}, expected {expected}"
        return took

    def count(self, folder):
        return len(os.listdir(f"/proc/{self.proc.pid}/{folder}"))

    def visitors(self, number):
        time.sleep(0.1)
        return self.visits[number]


ASKED = "asked origin.test"


def first(command):
    with Bench(command, listening=(2, 3)) as bench:
        bench.expect("127.0.0.2,127.0.0.3", ASKED, "try 127.0.0.2", "connected 127.0.0.2")
        assert bench.visitors(3) == 0, "tried an address it did not need"


def literal(command):
    """An address needs no lookup, but it is checked like any other."""
    with Bench(command, listening=(2,), host="127.0.0.2") as bench:
        bench.expect("127.0.0.3", "try 127.0.0.2", "connected 127.0.0.2")
    with Bench(command, listening=(2,), host="127.0.0.2", rule="public") as bench:
        bench.expect("127.0.0.3", "deny 127.0.0.2", "none allowed")
        assert bench.visitors(2) == 0


def system(command):
    """The platform's resolver knows this name without a network."""
    with Bench(command, listening=(1,), host="localhost", rule="system") as bench:
        said, _ = bench.open()
        assert said[-1] == "connected 127.0.0.1", said


def refused(command):
    """An address that refuses costs no waiting."""
    with Bench(command, listening=(4,)) as bench:
        # A client that waits does so each time. A busy machine or a cold start does not.
        took = min(bench.expect("127.0.0.2,127.0.0.3,127.0.0.4", ASKED, "try 127.0.0.2", "try 127.0.0.3", "try 127.0.0.4", "connected 127.0.0.4")
                   for _ in range(2))
        assert took < DELAY / 1000, f"took {took:.2f} s"
        bench.expect("127.0.0.2,127.0.0.3", ASKED, "try 127.0.0.2", "try 127.0.0.3", "failed")


def hurried(command):
    """A refusal lets the next address start at once, although another one is still silent."""
    with Bench(command, listening=(4,), silent=(2,)) as bench:
        took = bench.expect("127.0.0.2,127.0.0.3,127.0.0.4", ASKED, "try 127.0.0.2", "try 127.0.0.3", "try 127.0.0.4", "connected 127.0.0.4")
        assert DELAY / 1000 - 0.02 <= took < 2 * DELAY / 1000 - 0.02, f"took {took:.2f} s"


def silent(command):
    """A silent address has the time of one address to itself. Its socket does not stay behind."""
    with Bench(command, listening=(3, 4), silent=(2,)) as bench:
        bench.expect("127.0.0.3", ASKED, "try 127.0.0.3", "connected 127.0.0.3")
        before = bench.count("fd")
        for _ in range(3):
            took = bench.expect("127.0.0.2,127.0.0.3,127.0.0.4", ASKED, "try 127.0.0.2", "try 127.0.0.3", "connected 127.0.0.3")
            assert DELAY / 1000 - 0.02 <= took < DELAY / 1000 + SLACK, f"took {took:.2f} s"
        assert bench.visitors(4) == 0, "tried an address it did not need"
        assert bench.count("fd") <= before + 1, "left sockets open"


def limit(command):
    """One limit for all addresses."""
    with Bench(command, silent=(2, 3, 4, 5)) as bench:
        took = bench.expect("127.0.0.2,127.0.0.3,127.0.0.4,127.0.0.5", ASKED, *(f"try 127.0.0.{number}" for number in (2, 3, 4, 5)), "timeout")
        assert LIMIT / 1000 - 0.02 <= took < LIMIT / 1000 + SLACK, f"took {took:.2f} s"


def stuck(command):
    """A lookup that hangs ends with the limit. The next connections share it and cost no thread."""
    with Bench(command, listening=(2,)) as bench:
        took = bench.expect("hang", ASKED, "timeout")
        assert LIMIT / 1000 - 0.02 <= took < LIMIT / 1000 + SLACK, f"took {took:.2f} s"
        before = bench.count("task")
        for _ in range(3):
            assert bench.open()[0] == ["timeout"], "asked again while the first lookup still ran"
        assert bench.count("task") <= before + 1, "each lookup kept a thread"


def nowhere(command):
    with Bench(command, listening=(2,)) as bench:
        bench.expect("fail", ASKED, "failed")
        bench.expect(",", ASKED, "failed")
        bench.expect("127.0.0.2", ASKED, "try 127.0.0.2", "connected 127.0.0.2")


def again(command):
    """Each connection looks the name up, so a change is noticed."""
    with Bench(command, listening=(2, 3)) as bench:
        for number in (2, 3, 2):
            bench.expect(f"127.0.0.{number}", ASKED, f"try 127.0.0.{number}", f"connected 127.0.0.{number}")


def families(command):
    """Both families in turn, from the first one on, each address once. Documentation addresses go nowhere."""
    with Bench(command, listening=(9,)) as bench:
        said, _ = bench.open("127.0.0.2,127.0.0.3,127.0.0.2,2001:db8::1,2001:db8::2,127.0.0.9")
        tried = [line[4:] for line in said if line.startswith("try")]
        assert tried == ["127.0.0.2", "2001:db8::1", "127.0.0.3", "2001:db8::2", "127.0.0.9"], tried
        assert said[-1] == "connected 127.0.0.9", said


def many(command):
    """A long answer is not followed to its end."""
    with Bench(command, listening=(200,)) as bench:
        said, _ = bench.open(",".join(f"127.0.0.{number}" for number in range(100, 201)))
        assert Counter(line.split()[0] for line in said) == {"asked": 1, "try": 16, "failed": 1}, said


def rebound(command):
    """The rule sees the address that is dialed, whatever the name said before."""
    with Bench(command, listening=(2,), rule="public") as bench:
        bench.expect("127.0.0.2", ASKED, "deny 127.0.0.2", "none allowed")
        bench.expect("::ffff:127.0.0.2,10.0.0.1,169.254.169.254", ASKED, "deny 127.0.0.2", "deny 10.0.0.1", "deny 169.254.169.254", "none allowed")
        assert bench.visitors(2) == 0, "a connection reached a refused address"


def listed(command):
    """A caller's own rule."""
    with Bench(command, listening=(2, 3, 4), rule="only") as bench:
        bench.expect("127.0.0.4,127.0.0.3", ASKED, "deny 127.0.0.4", "try 127.0.0.3", "connected 127.0.0.3")
        bench.expect("127.0.0.4", ASKED, "deny 127.0.0.4", "none allowed")
        assert bench.visitors(4) == 0, "a connection reached a refused address"


def places(command):
    """A connection that never opened gives its place back. The pools have eight."""
    with Bench(command, listening=(2,)) as bench:
        for _ in range(9):
            bench.expect("127.0.0.3", ASKED, "try 127.0.0.3", "failed")
        bench.expect("127.0.0.2", ASKED, "try 127.0.0.2", "connected 127.0.0.2")


def beside(command):
    """While one request waits for a lookup, another one ends."""
    with Bench(command, listening=(2,)) as bench:
        def next_line():
            return bench.lines.get(timeout=TIMEOUT)
        bench.tell("answer 127.0.0.2")
        bench.tell("begin /slow")
        assert [next_line(), next_line()] == [ASKED, "try 127.0.0.2"]
        for _ in range(100):
            if bench.visits[2]:
                break
            time.sleep(0.01)
        bench.tell("answer hang")
        bench.tell("begin /other")
        assert next_line() == ASKED
        start = time.monotonic()
        bench.go.set()
        assert next_line() == "/slow connected 127.0.0.2"
        assert time.monotonic() - start < LIMIT / 2000, "the lookup held up another request"
        assert next_line() == "/other timeout"


def public(command):
    with Bench(command) as bench:
        wrong = []
        for line in VECTORS.read_text().splitlines():
            if line.startswith("#"):
                continue
            expected, address = line.split()
            bench.tell("public " + address)
            if bench.lines.get(timeout=TIMEOUT) != expected:
                wrong.append(address)
        assert not wrong, f"wrong about {wrong}"


CASES = [("the first address that answers", first), ("an IP address instead of a name", literal), ("the platform's resolver", system), ("addresses that refuse", refused),
         ("an address that never answers", silent), ("a refusal beside a silent address", hurried), ("one limit for all addresses", limit), ("a lookup that hangs", stuck),
         ("a name without an address", nowhere), ("a name whose address changes", again), ("both families in turn", families),
         ("a very long answer", many), ("a name that points inside", rebound), ("a caller's own rule", listed),
         ("public addresses", public)]
POOLED = [*CASES, ("a lookup beside another request", beside), ("places after failures", places)]


def failures(command, cases=None):
    """One line for each case that does not hold."""
    found = []
    if cases is None:
        cases = POOLED if command[-1] in ("--async", "--pool-connect") else CASES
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
    rust = [os.environ.get("RUST_CHECKS", "")]
    commands = {name: STREAMING[name] for name in ("csharp", "blood", "rattle")}
    commands |= {"csharp-pool": [*STREAMING["csharp"], "--pool-connect"], "blood-async": [*STREAMING["blood"], "--async"], "rattle-async": [*STREAMING["rattle"], "--async"]}
    names = sys.argv[1:] or [*commands]
    commands |= {"rust": rust, "rust-async": [*rust, "--async"]}
    failed = False
    for name in names:
        found = failures(commands[name])
        failed |= bool(found)
        print(name, *found, sep="\n  ") if found else print(name, "connect cases passed", flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
