"""Give several servers in one process one request body budget.

The probe takes a capacity and six ports. The first four share the budget: a
listener that can stop, a listener, and two hosts that accept for themselves.
The last two are listeners with four bytes of their own. The largest request
is three bytes, so a chunked upload reserves three. .NET and native Rattle
choose streaming for a whole listener and use one additional shared port."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import queue
import socket
import subprocess
import sys
import threading
import time

ADAPTERS = {
    ".NET 11": ["dotnet", "tests/library/csharp/bin/Release/net11.0/Checks.dll", "--body-budget"],
    "Blood": ["tests/library/blood/checks", "--body-budget"],
    "Native Rattle": ["src/rattle/bazel-bin/handler_checks", "--body-budget"],
}
HEAD = b"%s HTTP/1.1\r\nHost: a\r\nConnection: close\r\n%s\r\n"
UPLOAD = b"POST / HTTP/1.1\r\nHost: a\r\nConnection: close\r\nExpect: 100-continue\r\n%s\r\n\r\n"
TWO, THREE = UPLOAD % b"Content-Length: 2", UPLOAD % b"Content-Length: 3"
CHUNKS = UPLOAD % b"Transfer-Encoding: chunked"
GRANT, REFUSAL, REPLY = 100, 503, 200


def ports(count):
    with contextlib.ExitStack() as stack:
        probes = [stack.enter_context(socket.create_server(("127.0.0.1", 0))) for _ in range(count)]
        return [probe.getsockname()[1] for probe in probes]


class Peer:
    def __init__(self, port, data):
        self.socket = socket.create_connection(("127.0.0.1", port), 10)
        self.socket.sendall(data)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.socket.close()

    def send(self, data):
        self.socket.sendall(data)

    # Read one head and leave what follows on the socket.
    def status(self):
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            byte = self.socket.recv(1)
            if not byte:
                raise AssertionError(f"EOF after {head!r}")
            head += byte
        return int(head[9:12])

    def expect(self, name, wanted):
        got = self.status()
        if got != wanted:
            raise AssertionError(f"{name}: status {got}, expected {wanted}")

    def number(self):
        self.expect("report", REPLY)
        text = b""
        while part := self.socket.recv(64):
            text += part
        return int(text)


class Servers:
    def __init__(self, command, capacity, separate_stream):
        self.capacity = capacity
        for _ in range(5):
            self.ports = ports(7 if separate_stream else 6)
            self.streaming_port = self.ports[6 if separate_stream else 1]
            self.child = subprocess.Popen([*command, *map(str, (capacity, *self.ports))],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            if self.ready():
                return
            self.__exit__()
        raise RuntimeError("the servers did not start")

    # Another process can take a port before the probe binds it.
    def ready(self):
        limit = time.monotonic() + 5
        waiting = list(self.ports)
        while waiting and self.child.poll() is None and time.monotonic() < limit:
            try:
                with Peer(waiting[0], HEAD % (b"GET /free", b"")) as peer:
                    peer.number()
                waiting.pop(0)
            except (ConnectionError, AssertionError):
                time.sleep(0.01)
        return not waiting

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.child.kill()
        self.child.communicate()

    def report(self, name, port=None):
        with Peer(port or self.ports[1], HEAD % (f"GET /{name}".encode(), b"")) as peer:
            return peer.number()

    # A client can see a reply just before the server returns the charge.
    def free(self, name):
        limit = time.monotonic() + 5
        while (free := self.report("free")) != self.capacity:
            if free > self.capacity:
                raise AssertionError(f"more bytes free than the budget holds, {name}")
            if time.monotonic() > limit:
                raise AssertionError(f"{name}: {free} of {self.capacity} bytes free")
            time.sleep(0.005)

    def stop(self):
        self.child.stdin.write("stop\n")
        self.child.stdin.flush()
        lines = queue.Queue()
        threading.Thread(target=lambda: lines.put(self.child.stdout.readline()), daemon=True).start()
        if lines.get(timeout=10) != "stopped\n":
            raise AssertionError("the first listener did not stop")


# One peer holds two bytes. The other server must see that charge, and must
# see it go when the exchange completes or the peer disappears.
def between(servers, name, first, second):
    for complete in (True, False):
        with Peer(first, TWO) as holder:
            holder.expect(name, GRANT)
            with Peer(second, CHUNKS) as other:
                other.expect(f"{name}, chunks need three", REFUSAL)
            if (free := servers.report("free", second)) != 2:
                raise AssertionError(f"{name}: {free} bytes free, expected 2")
            with Peer(second, TWO) as other:
                other.expect(f"{name}, two fit", GRANT)
                other.send(b"ab")
                other.expect(f"{name}, second reply", REPLY)
            if complete:
                holder.send(b"ab")
                holder.expect(f"{name}, reply", REPLY)
        servers.free(f"{name} after {'completion' if complete else 'an abort'}")
        with Peer(second, THREE) as whole:
            whole.expect(f"{name}, whole request", GRANT)
            whole.send(b"abc")
            whole.expect(f"{name}, whole reply", REPLY)
        servers.free(f"{name} after reuse")


def separate(servers):
    one, two = servers.ports[4:6]
    with Peer(one, THREE) as first, Peer(two, THREE) as second, Peer(servers.ports[1], THREE) as shared:
        for peer, name in ((first, "first"), (second, "second"), (shared, "shared")):
            peer.expect(f"separate, {name}", GRANT)
    servers.free("separate")


# The application owns storage on this path. The budget stays untouched.
def streaming(servers, expected):
    with Peer(servers.streaming_port, HEAD % (b"POST /pull", b"Content-Length: 3\r\n") + b"abc") as peer:
        if (free := peer.number()) != expected:
            raise AssertionError(f"a streaming body left {free} bytes free")


# A listener that gives up on a stuck upload returns its charge to the
# servers that are still running.
def stopped(servers):
    first, second = servers.ports[:2]
    with Peer(first, THREE) as stuck:
        stuck.expect("stopping, stuck", GRANT)
        with Peer(second, THREE) as refused:
            refused.expect("stopping, before", REFUSAL)
        servers.stop()
        servers.free("a stopped listener")
        with Peer(second, THREE) as admitted:
            admitted.expect("stopping, after", GRANT)
    servers.free("both peers gone")


# A shared limit replaces the private four-byte default. Keep both requests
# on one listener so a second, per-listener ceiling cannot pass unnoticed.
def shared_capacity(servers):
    listener, host = servers.ports[1:3]
    with Peer(listener, THREE) as first, Peer(listener, THREE) as second:
        first.expect("expanded budget, first", GRANT)
        second.expect("expanded budget, second", GRANT)
        if (free := servers.report("free", host)) != 1:
            raise AssertionError(f"expanded budget: {free} bytes free, expected 1")
        with Peer(host, TWO) as other:
            other.expect("expanded budget, hosted", REFUSAL)
        streaming(servers, 1)
    servers.free("two simultaneous aborts")


# Many uploads compete across four servers.
def load(servers):
    # A reservation can precede the handler. Establish the peak of decoded
    # bytes held by handlers on this fresh group before adding contention.
    if (most := servers.report("most")) != 0:
        raise AssertionError(f"load: initial handler peak {most}, expected 0")
    with Peer(servers.ports[0], THREE) as peer:
        peer.expect("load, three fit", GRANT)
        peer.send(b"abc")
        peer.expect("load, three-byte reply", REPLY)
    servers.free("before load")
    if (most := servers.report("most")) != 3:
        raise AssertionError(f"load: handler peak {most} after one upload, expected 3")

    def one(i):
        chunked = i % 3 == 0
        with Peer(servers.ports[i % 4], CHUNKS if chunked else TWO) as peer:
            status = peer.status()
            if status == GRANT:
                peer.send(b"3\r\nabc\r\n0\r\n\r\n" if chunked else b"ab")
                peer.expect("load", REPLY)
            elif status != REFUSAL:
                raise AssertionError(f"load: status {status}")
            return status

    with ThreadPoolExecutor(16) as pool:
        results = list(pool.map(one, range(400)))
    servers.free("load")
    most = servers.report("most")
    if not 3 <= most <= servers.capacity or set(results) != {GRANT, REFUSAL}:
        raise AssertionError(f"load: held {most} of {servers.capacity}, "
                             f"served {results.count(GRANT)}, refused {results.count(REFUSAL)}")


def check(command, *, separate_stream=False):
    with Servers(command, 4, separate_stream) as servers:
        a, b, c, d = servers.ports[:4]
        for name, first, second in (("listeners", a, b), ("hosted connections", c, d),
                                    ("a listener and a hosted connection", b, c)):
            between(servers, name, first, second)
        separate(servers)
        streaming(servers, servers.capacity)
        stopped(servers)
    with Servers(command, 7, separate_stream) as servers:
        shared_capacity(servers)
        load(servers)


if __name__ == "__main__":
    for name in sys.argv[1:] or ADAPTERS:
        check(ADAPTERS[name], separate_stream=name in (".NET 11", "Native Rattle"))
        print(f"{name}: 9 shared body budget checks passed")
