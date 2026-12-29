"""Check one client that serves many hosts (spec/CLIENT-HOSTS.md).

The adapter connects every host to one port here and says which host it wanted. This side
plays all of them. It checks that a connection carries requests for one host only, and it
never closes one first, so it sees how many the client holds."""
import os
import random
import socket
import subprocess
import sys
import threading
import time

from tests.library.clients import STREAMING

TIMEOUT = 10
QUIET = 0.3
CASES = []


class Peer:
    """One connection. It belongs to the host of its first request."""

    def __init__(self, bench, end):
        self.bench, self.end, self.host, self.busy = bench, end, None, None
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        data = b""
        try:
            self.end = self.bench.over(self, self.end)
        except OSError as error:  # Also of TLS.
            self.bench.refused.append(error)
            self.end.close()
            self.bench.gone(self)
            return
        while True:
            try:
                part = self.end.recv(1 << 16)
            except OSError:
                part = b""
            if not part:
                self.end.close()
                self.bench.gone(self)
                return
            data += part
            while b"\r\n\r\n" in data:
                head, data = data.split(b"\r\n\r\n", 1)
                first, *fields = head.decode().split("\r\n")
                named = [line[6:] for line in fields if line.lower().startswith("host: ")]
                assert len(named) == 1, fields
                self.bench.arrived(self, first.split(" ")[1][1:], named[0])

    def reply(self):
        body = f"{self.host} answers".encode()
        self.busy = None
        self.end.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%b" % (len(body), body))


class Bench:
    usual = 80
    extra = ()  # More arguments for the client.

    def __init__(self, command, most=4, each=2, wait=5000, idle=30000, limit=None):
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.lock = threading.Condition()
        self.peers, self.requests, self.said, self.opened, self.mixed, self.refused = [], {}, {}, [], [], []
        self.most, self.top = most, 0
        self.sent = set()
        threading.Thread(target=self.accept, daemon=True).start()
        port = self.listener.getsockname()[1]
        self.process = subprocess.Popen([*command, "--hosts", *map(str, (port, most, each, wait, idle, *([limit] if limit else []), *self.extra))], text=True,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        threading.Thread(target=self.listen, daemon=True).start()

    def accept(self):
        while True:
            try:
                end = self.listener.accept()[0]
            except OSError:
                return
            with self.lock:
                self.peers.append(Peer(self, end))
                self.lock.notify_all()
                # The end of an older one came first, but its thread may not have run yet.
                self.lock.wait_for(lambda: len(self.peers) <= self.most, 1)
                self.top = max(self.top, len(self.peers))

    def over(self, peer, end):
        """What to read and write instead of the socket."""
        return end

    def gone(self, peer):
        with self.lock:
            self.peers.remove(peer)
            self.lock.notify_all()

    def arrived(self, peer, name, host):
        with self.lock:
            if peer.host not in (None, host):
                self.mixed.append((peer.host, host))
            peer.host = host
            peer.busy = name
            self.requests[name] = peer
            self.lock.notify_all()

    def listen(self):
        for line in self.process.stdout:
            first, _, rest = line.rstrip("\n").partition(" ")
            with self.lock:
                if first == "open":
                    self.opened.append(rest)
                else:
                    self.said[first] = rest
                self.lock.notify_all()

    def tell(self, *words):
        if words[0] == "send":
            assert words[1] not in self.sent
            self.sent.add(words[1])
        self.process.stdin.write("\t".join(words) + "\n")
        self.process.stdin.flush()

    def until(self, what, why, limit=TIMEOUT):
        with self.lock:
            assert self.lock.wait_for(what, limit), f"{why}. Said {self.said}, open {[(p.host, p.busy) for p in self.peers]}"

    def send(self, name, host):
        """Send a request and wait until it is here."""
        self.tell("send", name, host)
        self.until(lambda: name in self.requests, f"{name} did not arrive")
        return self.requests[name]

    def wait(self, name, host):
        """Send a request that cannot go out yet."""
        self.tell("send", name, host)
        time.sleep(QUIET)
        assert name not in self.requests and name not in self.said, f"{name} did not wait"

    def answer(self, name):
        peer = self.requests[name]
        peer.reply()
        self.until(lambda: name in self.said, f"{name} has no reply")
        assert self.said[name] == f"{peer.host} answers", self.said[name]

    def ask(self, name, host):
        peer = self.send(name, host)
        self.answer(name)
        return peer

    def fails(self, name, host, how):
        if name not in self.sent:
            self.tell("send", name, host)
        self.until(lambda: name in self.said, f"{name} has no answer")
        assert self.said[name] == how, f"{host!r}: {self.said[name]!r}, expected {how!r}"
        assert name not in self.requests

    def pools(self):
        with self.lock:
            self.said.pop("pools", None)
        self.tell("pools")
        self.until(lambda: "pools" in self.said, "no count")
        return int(self.said["pools"])

    def close(self):
        try:
            self.process.stdin.close()
            for peer in list(self.peers):
                if peer.busy:
                    peer.reply()
            self.process.wait(TIMEOUT)
        finally:
            self.process.kill()
            self.process.wait()
            self.process.stdout.close()
            self.listener.close()
        assert not self.mixed, f"one connection served two hosts: {self.mixed}"
        assert self.top <= self.most, f"{self.top} connections at once, at most {self.most} allowed"


def case(name, only="", **options):
    """`only` names the clients that a case is about, by a part of their name."""
    def add(run):
        CASES.append((name, run, options, only))
        return run
    return add


@case("a connection is used again for its host only")
def again(b):
    first = b.ask("1", "a.test")
    other = b.ask("2", "b.test")
    assert first is not other
    assert b.ask("3", "a.test") is first and b.ask("4", "b.test") is other
    assert b.opened == [f"a.test {b.usual}", f"b.test {b.usual}"], b.opened


@case("spellings of one origin")
def same(b):
    first = b.ask("1", "a.test")
    for i, host in enumerate(("A.Test", f"a.test:{b.usual}", f"a.TEST:0{b.usual}"), 2):
        assert b.ask(str(i), host) is first, host
    assert first.host == "a.test"


@case("origins that only look alike", most=16)
def alike(b):
    seen = []
    for i, host in enumerate(("a.test", "a.test:8080", "a.test.", f"a.test:{523 - b.usual}", "aa.test", "127.0.0.1", "[::1]", "[::1]:8080", "[0::1]")):
        peer = b.ask(str(i), host)
        assert peer.host == host and peer not in seen, host
        seen.append(peer)
    assert b.opened[6:8] == [f"::1 {b.usual}", "::1 8080"], b.opened


@case("an authority that is not one")
def bad(b):
    for i, host in enumerate(("", ":80", "a.test:0", "a.test:65536", "a.test:+80", "a.test:x", "a.test:80:80", "u@a.test", "a.test/x", "a b", "[::1",
                              "::1", "http://a.test", ".a.test", "a..test")):
        b.fails(f"r{i}", host, "refused")
    assert not b.opened and b.pools() == 0


@case("one host cannot take every place")
def each(b):
    b.send("1", "slow.test"), b.send("2", "slow.test")
    b.wait("3", "slow.test")
    b.ask("4", "b.test")
    b.answer("1")
    b.until(lambda: "3" in b.requests, "the third got no turn")
    b.answer("2"), b.answer("3")


@case("all hosts share one limit")
def together(b):
    for i, host in enumerate(("a.test", "a.test", "b.test", "c.test")):
        b.send(str(i), host)
    b.wait("late", "d.test")
    b.answer("2")
    b.until(lambda: "late" in b.requests, "the late one got no turn")
    for name in ("0", "1", "3", "late"):
        b.answer(name)


@case("an idle connection makes room, the oldest first")
def room(b):
    old, *rest = [b.ask(str(i), host) for i, host in enumerate(("a.test", "b.test", "c.test", "d.test"))]
    b.ask("next", "e.test")
    # The client closed it before, but another thread here has to notice.
    b.until(lambda: old not in b.peers, "the oldest is still open")
    assert all(peer in b.peers for peer in rest)


@case("another host has its turn before a busy one goes on", most=2, each=2)
def turn(b):
    b.send("1", "busy.test"), b.send("2", "busy.test")
    b.wait("3", "busy.test")
    b.wait("other", "b.test")
    b.wait("4", "busy.test")
    b.answer("1")
    b.until(lambda: "other" in b.requests, "the other host got no turn")
    assert "4" not in b.requests
    b.answer("other")
    b.until(lambda: "3" in b.requests, "the third got no turn")
    b.answer("2")
    b.until(lambda: "4" in b.requests, "the fourth got no turn")
    b.answer("3"), b.answer("4")


@case("a wait for the shared limit ends", most=2, each=2, wait=700)
def full(b):
    b.send("1", "a.test"), b.send("2", "a.test")
    begin = time.monotonic()
    b.tell("send", "3a", "b.test")
    b.fails("3", "b.test", "full"), b.fails("3a", "b.test", "full")
    took = time.monotonic() - begin
    assert 0.6 < took < 2, took
    # Those that gave up lost no place.
    b.answer("1"), b.answer("2")
    b.send("4", "b.test"), b.send("5", "c.test")
    b.answer("4"), b.answer("5")


@case("a host that is not used goes away", idle=400)
def leaves(b):
    b.ask("1", "a.test"), b.ask("2", "b.test")
    assert b.pools() == 2
    # The blocking clients have no timer. They look whenever they are called.
    time.sleep(0.6)
    assert b.pools() == 0
    b.until(lambda: not b.peers, "an idle connection stayed")
    b.ask("3", "a.test")


@case("a host without a server leaves nothing behind", most=2)
def absent(b):
    for i in range(20):
        b.fails(str(i), "closed.test", "unopened")
    assert b.pools() == 0
    b.send("a", "a.test"), b.send("b", "b.test")
    b.answer("a"), b.answer("b")


@case("a host that is slow to connect")
def slow(b):
    """It takes 1.5 s to look up or to connect. Others go on, and it gets both its requests."""
    b.tell("send", "s1", "slow.names"), b.tell("send", "s2", "slow.names")
    time.sleep(0.1)
    begin = time.monotonic()
    b.ask("1", "a.test"), b.ask("2", "b.test")
    assert time.monotonic() - begin < 1 and not {"s1", "s2"} & set(b.requests)
    b.until(lambda: "s1" in b.requests and "s2" in b.requests, "the slow host got no request")
    b.answer("s1"), b.answer("s2")


@case("closing ends the waits and the idle connections", most=2, each=2, wait=60000)
def closes(b):
    b.ask("idle", "a.test")
    b.send("1", "b.test")
    b.send("2", "b.test")
    b.wait("local", "b.test"), b.wait("shared", "c.test")
    b.tell("close")
    b.fails("local", "b.test", "closed"), b.fails("shared", "c.test", "closed")
    assert "closed" not in b.said, "did not wait for the running requests"
    b.answer("1"), b.answer("2")
    b.until(lambda: "closed" in b.said and not b.peers, "a connection is left")
    b.fails("after", "a.test", "closed")


@case("many requests to many hosts", most=6, each=3)
def many(b):
    turns = random.Random(406)
    names = [f"n{i}" for i in range(300)]
    waiting = set()
    for name in names:
        b.tell("send", name, turns.choice(("a.test", "A.test", "b.test:81", "c.test", "d.test", "e.test", "f.test:80", "g.test")))
        waiting.add(name)
        while len(waiting) > 12 or name == names[-1] and waiting:
            b.until(lambda: any(n in b.requests for n in waiting), "nothing arrives")
            ready = [n for n in waiting if n in b.requests]
            done = turns.choice(ready)
            waiting.discard(done)
            b.answer(done)
    assert b.pools() <= 6


@case("requests that wait hold no thread", only="-async", most=2, each=2, wait=60000)
def threads(b):
    b.send("1", "a.test"), b.send("2", "b.test")
    before = len(os.listdir(f"/proc/{b.process.pid}/task"))
    for i in range(200):
        b.tell("send", f"w{i}", f"{'ab'[i % 2]}{i % 7}.test")
    b.wait("last", "a.test")
    assert len(os.listdir(f"/proc/{b.process.pid}/task")) <= before
    for name in ("1", "2", *(f"w{i}" for i in range(200)), "last"):
        b.until(lambda: name in b.requests, f"{name} got no turn")
        b.answer(name)


@case("lookups that hang are limited", only="-async", most=2, each=1, limit=200)
def hanging(b):
    """Each keeps a thread for 4 s, although its request gives up after 200 ms. Rattle
    starts one for each, and four at most here. Blood has two tasks for them."""
    b.ask("1", "a.test")
    for i in range(4):
        b.fails(f"h{i}", f"hang{i}.test", "unopened")
    before, begin = len(os.listdir(f"/proc/{b.process.pid}/task")), time.monotonic()
    for i in range(4, 10):
        b.fails(f"h{i}", f"hang{i}.test", "unopened")
    assert time.monotonic() - begin < 3, "waited for a lookup"
    assert len(os.listdir(f"/proc/{b.process.pid}/task")) <= before, "more threads than lookups allowed"
    b.ask("2", "a.test")
    assert b.pools() == 1
    time.sleep(4)
    b.ask("3", "b.test")


def attempt(command, item, make=Bench):
    name, run, options, _ = item
    bench = make(command, **options)
    problem = None
    try:
        run(bench)
    except Exception as error:
        problem = f"{name}: {type(error).__name__} {error}"
    try:
        bench.close()
    except Exception as error:
        problem = problem or f"{name}: {type(error).__name__} {error}"
    return problem


def own_cases(name):
    return [item for item in CASES if item[3] in name]


def failures(command, cases=CASES, make=Bench):
    return [found for item in cases if (found := attempt(command, item, make))]


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    # "rust" is a rustc build of the Rattle checks. It carries no native verdict.
    commands = dict(STREAMING, rust=[os.environ.get("RUST_CHECKS", "")])
    commands |= {name + "-async": [*commands[name], "--async"] for name in ("blood", "rattle", "rust")}
    failed = False
    for name in sys.argv[1:] or [*STREAMING, "blood-async", "rattle-async"]:
        cases = own_cases(name)
        found = failures(commands[name], cases)
        failed |= bool(found)
        print(name, *found, sep="\n  ") if found else print(name, len(cases), "cases of one client for many hosts passed", flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
