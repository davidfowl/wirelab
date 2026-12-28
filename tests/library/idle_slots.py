"""Idle clients hold every slot. A new client must still get in.

A listener may close a connection only while it waits for its next request, only
when every slot is taken, and only when another client is queued (#55)."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import socket
import sys
import threading
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response

# Test at the C# default and at one place per worker in Blood and Rattle.
SLOTS = {"csharp": 128, "blood": 8, "rattle": 8}
# Blood and Rattle count connections apart from workers. Let the tests fill them
# with as many as they have workers: no limit per address, then the limit for all.
FULL = {name: ["0", str(SLOTS[name])] for name in ("blood", "rattle")}
GET = request(b"GET", b"/")
# A connection keeps its slot for this many requests if its next one is always here.
SHARE = 100
LIMIT = 1.0
IDLE_MS = 100
BUSY_ROUNDS = 40
BUSY_PAUSE_MS = 30
EARLY_PAUSE_MS = 50
# Closes chosen for one new client can reach their clients just after its reply.
SETTLE = .3


class Client:
    def __init__(self, port):
        self.peer = socket.create_connection(("127.0.0.1", port), 15)
        self.reader = self.peer.makefile("rb")

    def get(self, data=GET):
        self.peer.sendall(data)
        return self.reply()

    def reply(self):
        return response(self.reader, 200, HELLO)

    def closed(self):
        """Whether the server has ended the connection, without waiting."""
        self.peer.setblocking(False)
        try:
            return self.peer.recv(1, socket.MSG_PEEK) == b""
        except BlockingIOError:
            return False
        except ConnectionResetError:
            return True
        finally:
            self.peer.settimeout(15)

    def close(self):
        self.reader.close()
        self.peer.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class AdmissionMiss(AssertionError):
    """The new connection had a correct response but missed the target."""


def admitted(port, trace=None, before_reply=None):
    """Seconds until a new client has its entire verified reply."""
    start = time.monotonic_ns()
    if trace is not None:
        trace["start"] = start
    client = Client(port)
    try:
        if trace is not None:
            trace["connected"] = time.monotonic_ns()
            trace["port"] = client.peer.getsockname()[1]
        client.peer.sendall(GET)
        if trace is not None:
            trace["sent"] = time.monotonic_ns()
        if before_reply is not None:
            before_reply()
        client.reply()
        received = time.monotonic_ns()
        if trace is not None:
            trace["received"] = received
        return (received - start) / 1_000_000_000
    finally:
        client.close()


def idle(port, slots, silent, *, trace=None, before_reply=None):
    clients = []
    # Connections made together have no fixed order, so the last comes later.
    for count in (slots - 1, 1):
        time.sleep(.1)
        group = [Client(port) for _ in range(count)]
        if not silent:
            for client in group:
                client.get()
        clients += group
    time.sleep(.6)
    early = sum(client.closed() for client in clients)
    assert early == 0, f"{early} idle connections closed while nobody waited"
    timing = {} if trace is None else trace
    took = admitted(port, timing, before_reply)
    if took >= LIMIT:
        raise AdmissionMiss(f"a new client waited {took:.6f} s, client ns {timing}")
    time.sleep(SETTLE)
    kept = [client for client in clients if not client.closed()]
    gone = slots - len(kept)
    assert 1 <= gone <= max(1, slots // 8), f"closed {gone} connections for one client"
    assert clients[-1] in kept, "the connection idle for the shortest time was closed"
    for client in kept:
        client.get()
    for client in clients:
        client.close()
    return took


def started(port, slots, clock_tick_ms):
    """Every slot but one has begun a request. Only the idle one may go."""
    clients = [Client(port) for _ in range(slots)]
    for client in clients:
        client.get()
    half = len(GET) // 2
    for client in clients[:-1]:
        client.peer.sendall(GET[:half])
    time.sleep(.3)
    # Only this client can make room. Its next idle wait must begin AFTER
    # this send. Timestamp EOF before reading the new client's response.
    candidate = clients[-1]
    sent = time.monotonic()
    candidate.get()
    start = time.monotonic()
    waiter = Client(port)
    waiter.peer.sendall(GET)
    assert candidate.peer.recv(1) == b"", "expected EOF on the only idle connection"
    elapsed_ms = (time.monotonic() - sent) * 1000
    assert elapsed_ms + clock_tick_ms >= IDLE_MS, f"idle connection retired early within {elapsed_ms:.2f} ms"
    waiter.reply()
    took = time.monotonic() - start
    waiter.close()
    assert took < LIMIT, f"a new client waited {took:.1f} s"
    for client in clients[:-1]:
        client.get(GET[half:])
        client.close()
    candidate.close()
    return took, elapsed_ms


def busy(port, slots, *, trace=None, split=False, before_send=None):
    """Request a 30 ms pause. A scheduled sleep does not bound the idle gap.

    The split control (#120) includes the next GET's G in each write except
    the last. Keep the pause, but give the server a request to wait for.
    """
    initial_get = GET + GET[:1] if split else GET
    follow_up = GET[1:] if split else GET
    with_next = follow_up + GET[:1] if split else GET
    clients = [Client(port) for _ in range(slots)]
    if trace is not None:
        from threading import Lock

        failures = Lock()
        trace["clients"] = [dict(port=c.peer.getsockname()[1], sends=[], sent=[], replies=[], sleep=[])
                            for c in clients]
        if split:
            for row in trace["clients"]:
                row["prefix"] = []
        trace["waiter"] = {}
        trace.pop("first", None)

    def record_failure(index, number, now, error):
        failure = dict(index=index, number=number, failed=now, error=repr(error))
        trace["clients"][index]["failure"] = failure
        # Workers can report failures out of timestamp order.
        with failures:
            if "first" not in trace or now < trace["first"]["failed"]:
                trace["first"] = failure

    def announced(client, fields):
        """RFC 9112 §9.6. Send nothing more after a reply that ends the
        connection. Queue for a slot again like any other client (#264)."""
        if not fields or fields.get("Connection", "").lower() != "close":
            return client
        assert client.reader.read() == b"", "bytes after the last reply"
        client.close()
        return Client(port)

    initial = []
    for index, client in enumerate(clients):
        sent = time.monotonic_ns()
        if trace is not None:
            row = trace["clients"][index]
            row["sends"].append(sent)
            if split:
                row["prefix"].append(sent)
        try:
            fields = client.get(initial_get)
            if trace is not None and trace.get("measure_reuse"):
                assert fields.get("Connection", "").lower() != "close", "close before waiter"
        except (AssertionError, OSError) as error:
            if trace is not None:
                record_failure(index, 0, time.monotonic_ns(), error)
            for peer in clients:
                peer.close()
            raise
        replied = time.monotonic_ns()
        initial.append((sent, replied))
        if trace is not None:
            row["replies"].append(replied)

    def work(index, client):
        previous, replied = initial[index]
        row = trace["clients"][index] if trace is not None else None
        longest = 0
        try:
            for number in range(1, BUSY_ROUNDS + 1):
                data = with_next if number < BUSY_ROUNDS else follow_up
                if before_send is not None:
                    row.setdefault("peeks", []).append(before_send(client.peer))
                sent = time.monotonic_ns()
                pause = (sent - replied) / 1_000_000
                longest = max(longest, pause)
                if row is not None:
                    # In split mode sends[number] starts this suffix and
                    # prefix[number] starts the next request in the same write.
                    # An attempt alone cannot establish how many bytes arrived.
                    row["sends"].append(sent)
                    if split and number < BUSY_ROUNDS:
                        row["prefix"].append(sent)
                try:
                    if row is None:
                        client = announced(client, client.get(data))
                    else:
                        client.peer.sendall(data)
                        row["sent"].append(time.monotonic_ns())
                        port_before = client.peer.getsockname()[1]
                        fields = client.reply()
                        # #341. A verified closing reply precedes EOF and the new
                        # handshake. Keep the original loop timestamps as well.
                        if trace.get("measure_reuse"):
                            row.setdefault("verified", []).append(time.monotonic_ns())
                            if fields.get("Connection", "").lower() == "close":
                                row.setdefault("announced", []).append(number)
                        client = announced(client, fields)
                        if client.peer.getsockname()[1] != port_before:
                            row.setdefault("reconnected", []).append([number, client.peer.getsockname()[1]])
                except (AssertionError, OSError) as error:
                    now = time.monotonic_ns()
                    if trace is not None:
                        record_failure(index, number, now, error)
                    raise AssertionError(
                        f"busy client {index}, follow-up {number}: {error!r}, "
                        f"{pause:.2f} ms from reply to send, "
                        f"{(now - sent) / 1_000_000:.2f} ms since send, "
                        f"{(now - previous) / 1_000_000:.2f} ms since previous send"
                    ) from error
                previous, replied = sent, time.monotonic_ns()
                if row is not None:
                    row["replies"].append(replied)
                    before = time.monotonic_ns()
                time.sleep(BUSY_PAUSE_MS / 1000)
                if row is not None:
                    row["sleep"].append([before, time.monotonic_ns()])
            return longest
        finally:
            client.close()

    def wait_for_slot():
        timing = trace["waiter"] if trace is not None else None
        try:
            return admitted(port, trace=timing)
        except (AssertionError, OSError) as error:
            if timing is not None:
                timing.update(failed=time.monotonic_ns(), error=repr(error))
            raise

    with ThreadPoolExecutor(slots + 1) as pool:
        jobs = [pool.submit(work, i, client) for i, client in enumerate(clients)]
        time.sleep(.2)
        waiter = pool.submit(wait_for_slot)
        longest = max(job.result() for job in jobs)
        return waiter.result(), longest


def early(port, slots):
    """Clients whose next request has always begun fill the listener (#350).

    Each may keep its slot for SHARE requests. Then a reply gives it up."""
    clients = [Client(port) for _ in range(slots)]
    ahead = GET[1:] + GET[:1]
    first = SHARE * 3 // 5
    for client in clients:
        client.peer.sendall(GET[:1] + ahead * first)
    for client in clients:
        for _ in range(first):
            assert client.reply().get("Connection", "").lower() != "close", "closed with nobody waiting"
    stop, served, ended = threading.Event(), [first] * slots, {}

    def work(index, client):
        while not stop.is_set():
            client.peer.sendall(ahead)
            fields = client.reply()
            served[index] += 1
            if served[index] == SHARE:
                shares.append(time.monotonic())
            if fields.get("Connection", "").lower() == "close":
                ended[index] = served[index]
                return
            time.sleep(EARLY_PAUSE_MS / 1000)

    shares = []
    with ThreadPoolExecutor(slots) as pool:
        try:
            jobs = [pool.submit(work, i, client) for i, client in enumerate(clients)]
            # This one may wait until a client has had its share.
            with Client(port) as late:
                try:
                    late.get()
                except TimeoutError:
                    assert not shares, f"a new client still waits {time.monotonic() - shares[0]:.2f} s after a client had its share"
                    raise
            done = time.monotonic()
        finally:
            stop.set()
        for job in jobs:
            job.result()
    for client in clients:
        client.close()
    assert ended and min(ended.values()) >= SHARE, f"closed after {sorted(ended.values())} requests"
    took = done - min(shares)
    assert took < LIMIT, f"a new client waited {took:.2f} s after a client had its share"
    return took, min(ended.values())


def queue(port, slots):
    """As many new clients as slots arrive at once behind idle ones."""
    clients = [Client(port) for _ in range(slots)]
    for client in clients:
        client.get()
    with ThreadPoolExecutor(slots) as pool:
        slowest = max(pool.map(lambda _: admitted(port), range(slots)))
    for client in clients:
        client.close()
    return slowest


def open_files(process):
    return len(list(Path(f"/proc/{process.pid}/fd").iterdir()))


def descriptors(process, port, slots):
    """Neither repeated waits nor new connections may collect descriptors."""
    def held():
        return len(list(Path(f"/proc/{process.pid}/fd").iterdir()))

    def visit(rounds):
        clients = [Client(port) for _ in range(slots)]
        for _ in range(rounds):
            for client in clients:
                client.get()
        count = held()
        for client in clients:
            client.close()
        return count

    before = visit(1)
    waited = visit(50) - before
    for _ in range(20):
        visit(2)
    replaced = visit(1) - before
    assert max(waited, replaced) <= slots, f"{waited} more descriptors after waits, {replaced} after new connections"
    return max(waited, replaced)


def one_waiter(port, slots):
    """#303. A single arrival cannot spend a three-connection budget."""
    with ExitStack() as stack:
        def connect():
            peer = Client(port)
            stack.callback(peer.close)
            assert peer.get().get("Connection", "").lower() != "close", "unexpected final reply"
            return peer

        time.sleep(SETTLE)  # Let the startup probe release its slot.
        oldest = connect()
        time.sleep(.020)
        others = [connect() for _ in range(slots - 1)]
        time.sleep(SETTLE)
        assert not any(peer.closed() for peer in [oldest, *others]), "closed before pressure"
        start = time.monotonic()
        newcomer = connect()
        took = time.monotonic() - start
        if took >= LIMIT:
            raise AdmissionMiss(f"a new client waited {took:.6f} s")
        time.sleep(SETTLE)
        assert oldest.closed(), "oldest owner kept its slot"
        assert not any(peer.closed() for peer in others), "extra retirement for one waiter"
        for peer in [*others, newcomer]:
            assert peer.get().get("Connection", "").lower() != "close", "unexpected close on reuse"
        return took


def after_handover(port, delay):
    """An announced handover has just made room for a partial request."""
    # The shared driver uses Client above. Import it after defining that class.
    from tests.server.admission.handover.window.gap.identity.capture import wave

    time.sleep(SETTLE)
    row = dict(delay_ms=delay, starts=[], initial=[])
    wave(port, row)
    if delay:
        lag = (row["reuse_send_ns"] - row["target_ns"]) / 1e6
        assert "reuse_reply_ns" in row and row["announced"], f"lost returning GET, send lag {lag:.2f} ms"
    if not row["waiter_ok"]:
        raise AdmissionMiss(f"second waiter exceeded deadline at {row['duration_ms']:.2f} ms")
    return row["duration_ms"]


def check(name):
    command, port = EXAMPLES[name]
    slots = SLOTS[name]
    with server(command + [str(port), *FULL.get(name, [])], port) as process:
        print(name, f"{slots} idle after a reply, new client in {idle(port, slots, False) * 1000:.0f} ms", flush=True)
        print(name, f"{slots} never sent a byte, new client in {idle(port, slots, True) * 1000:.0f} ms", flush=True)
        # C# timestamps the beginning of a wait in whole milliseconds.
        took, elapsed = started(port, slots, 1 if name == "csharp" else 0)
        print(name, f"{slots - 1} partial requests finished, EOF by {elapsed:.2f} ms, new client in {took * 1000:.0f} ms", flush=True)
        before = open_files(process)
        took, longest = busy(port, slots)
        print(name, f"{slots} busy clients finished, longest pause {longest:.2f} ms, new client in {took * 1000:.0f} ms", flush=True)
        took, count = early(port, slots)
        print(name, f"{slots} clients always early, one gave up its slot after {count} requests, new client in {took * 1000:.0f} ms", flush=True)
        print(name, f"{slots} queued clients behind {slots} idle, slowest {queue(port, slots) * 1000:.0f} ms", flush=True)
        time.sleep(SETTLE)
        grown = open_files(process) - before
        assert grown <= slots, f"{grown} more descriptors after a full listener"
        print(name, f"{50 * slots} waits and {20 * slots} connections, {descriptors(process, port, slots)} more descriptors", flush=True)

    if name == "blood":
        # With eight slots the budget is one, hiding a stale queue observation.
        with server(command + [str(port), "0", "24"], port):
            took = one_waiter(port, 24)
            print(name, f"one waiter in {took * 1000:.0f} ms, 24 connections reused", flush=True)
        for delay in (350, 0):
            with server(command + [str(port), *FULL[name]], port):
                elapsed = after_handover(port, delay)
                case = "return after 350 ms" if delay else "quiet owner"
                print(name, f"{case}, second waiter in {elapsed:.1f} ms", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("run without -O")
    for name in sys.argv[1:] or SLOTS:
        check(name)
