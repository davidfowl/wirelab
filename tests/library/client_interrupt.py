"""Interrupt the three public clients at every point of an exchange (#400).

The peer sends the first bytes of a reply, or reads the first bytes of an upload. Then it goes
silent, ends its side or resets the connection, or the caller gives up. The call must fail once
and in time. The connection must close without another byte. Before each round, requests that
the peer answers only when all have arrived show that every place in the pool is free."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os
import queue
import socket
import struct
import subprocess
import sys
import threading
import time

from tests.library.client_pool import Bench, OK
from tests.library.clients import STREAMING

PLACES = 48
BIG = 4 << 20  # More than loopback sockets hold, so an unread upload stays in the client.
SOON = 1.5  # The adapters allow an exchange two seconds. Only silence may take that long.
LATE = 3.5
UPLOAD_LATE = 5.5  # Rattle's clients allow two seconds to write and then two to read.
HEAD = b"HTTP/1.1 200 OK\r\n"
REPLIES = {
    "length": HEAD + b"Content-Length: 5\r\n\r\nhello",
    "chunks": HEAD + b"Transfer-Encoding: chunked\r\n\r\n3;a=b\r\nhel\r\n2\r\nlo\r\n0\r\nX: y\r\n\r\n",
    "hints": b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n" + HEAD + b"Content-Length: 2\r\n\r\nok",
    "until the end": HEAD + b"\r\nhello",
}
CONTINUE = b"HTTP/1.1 100 Continue\r\n\r\n"


@dataclass(frozen=True)
class Case:
    path: str
    name: str
    event: str  # silence, end, reset or give up
    sent: bytes = b""  # What the peer sends before the event.
    read: int = 0  # How much of the content it reads before the event.
    after: bytes = b""  # What the client may still send after it.
    limit: float = LATE


def cases(event, expect):
    found = []

    def add(kind, name, **more):
        found.append(Case(f"/{kind}{len(found)}", f"{name}, {event}", event, **more))

    limit = LATE if event == "silence" else SOON
    for name, reply in REPLIES.items():
        for size in range(len(reply)):
            # The end of the connection completes this reply, but only after its head.
            if event == "end" and name == "until the end" and size >= reply.index(b"hello"):
                continue
            add("get", f"{name}, {size} bytes of the reply", sent=reply[:size], limit=limit)
    for size in (0, 1, 100_000, BIG - 1, BIG):
        add("big", f"{size} bytes of the upload", read=size, limit=UPLOAD_LATE if event in ("silence", "end") else SOON)
    if expect:
        for size in range(len(CONTINUE) + 1):
            silent = event not in ("end", "reset")
            # A silent peer gets the content after a second. So does one that asked for it.
            after = b"ok" if size == len(CONTINUE) or silent and size == 0 else b""
            add("expect", f"{size} bytes of 100 Continue", sent=CONTINUE[:size], after=after, limit=limit)
    return found


def reset(peer):
    peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    peer.close()


class Peer:
    """Answers the warm requests together and interrupts the others."""

    def __init__(self, bench):
        self.bench, self.plan, self.lock = bench, {}, threading.Lock()
        self.seen, self.reached, self.told, self.errors, self.open = {}, {}, {}, [], 0
        self.idle = threading.Condition(self.lock)
        self.warm = threading.Barrier(PLACES)
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while True:
            try:
                peer = self.bench.listener.accept()[0]
            except TimeoutError:
                continue
            except OSError:
                return
            with self.lock:
                self.open += 1
            threading.Thread(target=self.serve, args=(peer,), daemon=True).start()

    def serve(self, peer):
        peer.settimeout(10)
        path = "?"
        try:
            with peer:
                while True:
                    path, data = self.head(peer)
                    if path is None:
                        return
                    if path.startswith("/warm"):
                        self.warm.wait(10)
                        peer.sendall(OK)
                        continue
                    self.interrupt(peer, self.plan[path], data)
                    took = time.monotonic() - self.told.get(path, time.monotonic())
                    assert took < SOON, f"the client left the connection open for {took:.1f} s"
                    return
        except (AssertionError, OSError, KeyError, threading.BrokenBarrierError) as error:
            with self.lock:
                self.errors.append(f"{self.plan[path].name if path in self.plan else path}: {error or type(error).__name__}")
        finally:
            with self.lock:
                self.open -= 1
                self.idle.notify_all()

    def head(self, peer):
        data = b""
        while b"\r\n\r\n" not in data:
            part = peer.recv(4096)
            if not part:
                assert not data, f"a request that stops: {data!r}"
                return None, b""
            data += part
        head, data = data.split(b"\r\n\r\n", 1)
        path = head.split(b" ")[1].decode()
        with self.lock:
            self.seen[path] = self.seen.get(path, 0) + 1
        return path, data

    def interrupt(self, peer, case, data):
        left = case.read - len(data)
        while left > 0:
            part = peer.recv(min(left, 65536))
            assert part, "the client closed before the event"
            left -= len(part)
        peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        peer.sendall(case.sent)
        if case.event == "end":
            peer.shutdown(socket.SHUT_WR)
        with self.lock:
            self.reached[case.path] = time.monotonic()
            self.idle.notify_all()
        if case.event == "reset":
            return reset(peer)
        if case.path.startswith("/big"):
            # Read the rest only after the call ended, or reading could help it end. The kernel
            # delivers what it holds before it shows the close.
            with self.lock:
                assert self.idle.wait_for(lambda: case.path in self.told, 12), "the call never ended"
            try:
                while peer.recv(1 << 20):
                    pass
            except ConnectionResetError:
                pass
            except TimeoutError:
                raise AssertionError("the client left the connection open") from None
            return
        rest = b""
        try:
            while part := peer.recv(4096):
                rest += part
        except ConnectionResetError:
            pass
        except TimeoutError:
            raise AssertionError("the client left the connection open") from None
        assert case.after.startswith(rest), f"sent {rest!r} after the event"

    def tell(self, path):
        with self.lock:
            self.told[path] = time.monotonic()
            self.idle.notify_all()

    def settled(self):
        with self.lock:
            assert self.idle.wait_for(lambda: self.open == 0, 12), f"{self.open} connections stay open"

    def wait(self, path):
        with self.lock:
            assert self.idle.wait_for(lambda: path in self.reached, 5), "the request never arrived"


def rounds(command, plan, give_up, collected):
    """Each round fills the pool, which shows that every place is free, and interrupts one request on each connection."""
    with Bench(command, most=PLACES, wait=20000) as bench:
        peer = Peer(bench)
        try:
            for start in range(0, len(plan) + PLACES, PLACES):
                now = plan[start:start + PLACES]
                warm = [f"/warm{start + n}" for n in range(PLACES)]
                bench.tell(*("send " + path for path in warm))
                bench.says(*(path + " 200" for path in warm))
                interrupt(bench, peer, now, give_up, collected)
                if collected or peer.errors or not now:
                    break  # The last round only shows that the places came back.
        finally:
            # A broken client can stop the round. Say first what the peer saw.
            with peer.lock:
                collected += peer.errors
                collected += [f"{path}: sent {count} times" for path, count in peer.seen.items() if count > 1]
        missed = [case.name for case in plan if case.path not in peer.reached]
        # A cancel after half a second can come before the request on a busy machine.
        if not collected and len(missed) > (len(plan) // 4 if give_up == "cancel" else 0):
            collected.append(f"{len(missed)} requests never arrived, such as {missed[0]}")


def says(case):
    """Whether the request may have been sent, and why it failed."""
    return "failed " + {"end": "ended", "reset": "ended", "silence": "timedout", "give up": "cancelled"}[case.event]


def interrupt(bench, peer, now, give_up, collected):
    for case in now:
        peer.plan[case.path] = case
    for case in now:
        bench.tell(f"{give_up or 'send'} {case.path}")
        if give_up == "drop":
            peer.wait(case.path)
            bench.tell("now")
    # The peer has every one of these requests, so no answer may say that nothing was sent.
    wanted = {f"{case.path} {says(case)}": case for case in now}
    for _ in now:
        line = bench.lines.get(timeout=12)
        path = str(line).split(" ")[0]
        peer.tell(path)
        if str(line).endswith(" dropped"):  # In Rattle nobody is left to be told.
            line = path + " failed cancelled"
        case = wanted.pop(line, None)
        if case is None and line == f"{path} cancelled" and path not in peer.seen:
            continue  # A busy machine: the caller gave up before the request left.
        if case is None:
            collected.append(f"{peer.plan[path].name if path in peer.plan else path}: said {line!r}")
            continue
        took = time.monotonic() - peer.reached.get(path, time.monotonic())
        if took > case.limit:
            collected.append(f"{case.name}: took {took:.1f} s")
    # In a shorter round some idle connections stay.
    if len(now) == PLACES:
        peer.settled()


# How the caller of each client can give up.
GIVE_UP = {"csharp": "cancel", "blood": "cancel", "rattle": None, "rust": None}


EVENTS = ("end", "reset", "silence", "give up")


def failures(command, name, events=EVENTS):
    """The first broken cases of one client."""
    waits = not name.endswith("-async")  # Those pools refuse Expect: 100-continue.
    give_up = GIVE_UP[name] if waits else "drop"
    count, found = 0, []
    for event in events:
        if event == "give up" and give_up is None:
            continue
        plan = cases(event, waits)
        count += len(plan)
        try:
            rounds(command, plan, give_up if event == "give up" else None, found)
        except (AssertionError, OSError, subprocess.SubprocessError, queue.Empty) as error:
            found.append(f"{event}: {error or type(error).__name__}")
        if found:
            break
    return count, found


def main():
    if not __debug__:
        raise SystemExit("Run without -O")
    rust = os.environ.get("RUST_CHECKS", "")  # A rustc build. It carries no native verdict.
    commands = dict(STREAMING, rust=[rust])
    commands |= {f"{name}-async": [*commands[name], "--async"] for name in ("rattle", "rust", "blood")}
    names = sys.argv[1:] or [*STREAMING, "rattle-async", "blood-async"]
    failed = False
    with ThreadPoolExecutor(2) as pool:
        for name, (count, found) in zip(names, pool.map(lambda name: failures(commands[name], name), names)):
            failed |= bool(found)
            print(name, *found[:8], sep="\n  ") if found else print(name, count, "interrupted exchanges passed", flush=True)
    raise SystemExit(failed)


if __name__ == "__main__":
    main()
