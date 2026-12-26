"""Switch processes on one inherited listener, keeping each HTTP attempt visible."""
import argparse
from contextlib import ExitStack
from itertools import permutations
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from time import monotonic_ns, process_time_ns

from .build import app, hashes

MODES = ("serial", "staged", "warm")
CONTROLS = ("dependent", "expire", "reject")
QUEUES = (1, 128)
WAIT = 15


def order():
    for direction in ("on", "no"):
        for mode in CONTROLS:
            yield direction, mode, 1, 0
    for block, modes in enumerate(permutations(MODES)):
        for direction in ("on", "no") if block % 2 == 0 else ("no", "on"):
            for count in QUEUES:
                for mode in modes:
                    yield direction, mode, count, block


def method(i):
    return "POST" if i > 0 and i % 2 == 0 else "GET"


class Host:
    def __init__(self, stack, apps, who, listener):
        self.who = who
        fd = listener.fileno()
        self.proc = stack.enter_context(subprocess.Popen(
            ["dotnet", apps[who], str(fd), who], pass_fds=(fd,),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
        stack.callback(self.abort)

    def abort(self):
        if self.proc.poll() is None:
            self.proc.kill()

    def rss(self):
        for line in Path(f"/proc/{self.proc.pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:") and line.endswith(" kB"):
                return int(line.split()[1])
        raise ValueError("missing process memory")

    def send(self, command):
        self.proc.stdin.write(command + "\n")
        self.proc.stdin.flush()

    def expect(self, word):
        line = self.proc.stdout.readline().strip()
        if line != word:
            raise ValueError(f"{self.who}: expected {word}, got {line}")

    def finish(self, state):
        if state:
            self.expect(state)
        result = json.loads(self.proc.stdout.readline())
        if self.proc.wait(timeout=WAIT) or self.proc.stdout.read():
            raise ValueError("unexpected exit")
        return result


class Peer:
    def __init__(self, stack, address):
        self.sock = stack.enter_context(socket.create_connection(address, timeout=WAIT))
        self.stream = stack.enter_context(self.sock.makefile("rb"))

    def send(self, i, events, due):
        extra = b"Content-Length: 3\r\n" if method(i) == "POST" else b""
        if i == 2:
            extra += b"Expect: 100-continue\r\n"
        data = (f"{method(i)} /{i} HTTP/1.1\r\nHost: a\r\n".encode() + extra + b"\r\n")
        if extra and i != 2:
            data += b"abc"
        events[i] = [due, monotonic_ns(), None, None, None]
        self.sock.sendall(data)
        if i == 2 and self.stream.read(25) != b"HTTP/1.1 100 Continue\r\n\r\n":
            raise ValueError("missing upload grant")

    def read(self, i, expected, events):
        if self.stream.readline(512) != b"HTTP/1.1 200 OK\r\n":
            raise ValueError(f"request {i} missing final status")
        lengths = []
        while (field := self.stream.readline(512)) != b"\r\n":
            if not field.endswith(b"\r\n") or field.lower().startswith(b"transfer-encoding:"):
                raise ValueError("unexpected response framing")
            if field.lower().startswith(b"content-length:"):
                lengths.append(int(field.split(b":")[1]))
        body = f"{expected}:{i}:{method(i)}:{3 if method(i) == 'POST' else 0}".encode()
        if lengths != [len(body)] or self.stream.read(len(body)) != body:
            raise ValueError(f"wrong reply to {i}")
        events[i][3:] = [monotonic_ns(), expected]

    def close(self):
        self.sock.shutdown(socket.SHUT_WR)
        if self.stream.read(1):
            raise ValueError("trailing response data")


def swap(apps, point, after_drain):
    direction, mode, count, _ = point
    first, second = direction
    events, times, reports = {}, {}, {}
    origin = monotonic_ns()

    def mark(key):
        times[key] = monotonic_ns()

    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0), backlog=1024))
        listener.setblocking(False)
        address = listener.getsockname()
        a = Host(stack, apps, first, listener)
        a.expect("ready")
        a.send("go")
        a.expect("go")
        held = Peer(stack, address)
        held.send(1, events, monotonic_ns())
        held.read(1, first, events)
        held.send(2, events, monotonic_ns())
        mark("grant")

        # Reuse a second connection while the replacement starts. The first
        # connection keeps its admitted upload until the supervisor stops A.
        client_cpu = process_time_ns()
        mark("intent")
        if mode != "serial":
            mark("spawn")
            b = Host(stack, apps, second, listener)
        progress = Peer(stack, address)
        progress.send(3, events, times["intent"])
        progress.read(3, first, events)
        if mode != "serial":
            b.expect("ready")
            mark("ready")
        if mode in ("warm", *CONTROLS):
            b.send("warm")
            private = Peer(stack, ("127.0.0.1", int(b.proc.stdout.readline())))
            private.send(0, events, monotonic_ns())
        progress.send(4, events, monotonic_ns())
        progress.read(4, first, events)
        progress.close()
        if mode in ("warm", *CONTROLS):
            private.read(0, second, events)
            private.close()
            b.send("end")
            b.expect("warm")
            mark("warm")
        # A point-in-time sum, including shared pages in both processes.
        mark("sample")
        memory = [a.rss(), None if mode == "serial" else b.rss()]
        mark("sampled")
        if mode == "reject":
            b.send("reject")
            reports[second] = b.finish("rejected")
            mark("rejected")
        else:
            mark("stop")
            a.send("expire" if mode == "expire" else "stop")
            a.expect("stopping")
            mark("cancelled")

        mark("queue")
        clients = []
        for i in range(5, 5 + count):
            peer = Peer(stack, address)
            peer.send(i, events, times["queue"])
            clients.append(peer)
        mark("queued")

        def release():
            mark("release")
            held.sock.sendall(b"abc")

        def finish_old():
            held.read(2, first, events)
            held.close()
            reports[first] = a.finish("drained")
            mark("exit")

        if mode in MODES:
            release()
        if mode == "serial":
            if after_drain:
                # Start B as soon as A has given up the listener. Keep
                # report generation and process exit off the critical path.
                held.read(2, first, events)
                held.close()
                a.expect("drained")
                mark("drained")
            else:
                finish_old()
            mark("spawn")
            b = Host(stack, apps, second, listener)
            b.expect("ready")
            mark("ready")
        elif mode == "expire":
            # Remove the model's circular wait only by letting the deadline
            # fire. No upload body, retry or fabricated application result.
            if held.stream.read(1):
                raise ValueError("unexpected response after interrupted upload")
            mark("eof")
            reports[first] = a.finish("expired")
            mark("exit")

        if mode != "reject":
            mark("permit")
            b.send("go")
            b.expect("go")
        for i, peer in enumerate(clients, 5):
            peer.read(i, first if mode == "reject" else second, events)
        mark("answered")
        for peer in clients:
            peer.close()
        if mode in ("dependent", "reject"):
            release()
        if mode == "reject":
            mark("stop")
            a.send("stop")
            a.expect("stopping")
            mark("cancelled")
        if mode == "serial" and after_drain:
            reports[first] = a.finish(None)
            mark("exit")
        elif mode not in ("serial", "expire"):
            finish_old()
        if mode != "reject":
            b.send("stop")
            b.expect("stopping")
            reports[second] = b.finish("drained")
        if not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) or os.get_blocking(listener.fileno()):
            raise ValueError("supervisor lost the listening socket or nonblocking mode")
        client_cpu = process_time_ns() - client_cpu

    for who, report in reports.items():
        for call in report.pop("calls"):
            i = call["id"]
            if (events[i][2] is not None or events[i][4] != who or call["method"] != method(i)
                    or call["bytes"] != (3 if method(i) == "POST" else 0)):
                raise ValueError(f"handler ownership or input mismatch for {i}")
            events[i][2] = call["at"]
    observations = [[i, *(None if t is None else t - origin for t in stamps[:4]), stamps[4]]
                    for i, stamps in sorted(events.items())]
    return dict(point=point, times={k: t - origin for k, t in times.items()}, requests=observations,
                rss=memory, processes=reports, client=client_cpu)


def timeout(*_):
    raise TimeoutError("handover did not finish")


def capture(work, smoke, after_drain):
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2":
        raise ValueError("set DOTNET_PROCESSOR_COUNT=2")
    from .replay import validate

    binaries = hashes(work)
    apps = {label: app(work, label) for label in binaries}
    print(json.dumps(binaries), flush=True)
    signal.signal(signal.SIGALRM, timeout)
    for point in order():
        if smoke and (point[0] != "on" or point[3] != 0):
            continue
        print(*point, file=sys.stderr, flush=True)
        signal.alarm(3 * WAIT)
        try:
            row = swap(apps, point, after_drain)
            print(json.dumps(row, separators=(",", ":")), flush=True)
            validate(row, after_drain)
        finally:
            signal.alarm(0)
    if hashes(work) != binaries:
        raise ValueError("build changed during measurement")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--after-drain", action="store_true", help="launch serial B before A reports and exits")
    args = parser.parse_args()
    capture(args.work, args.smoke, args.after_drain)
