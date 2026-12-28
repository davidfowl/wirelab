"""Exercise a supervisor-owned HTTP/1.1 accept queue across Linux processes."""
import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import json
import os
from pathlib import Path
from runpy import run_path
import select
import shutil
import socket
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
PROBES = Path("tests/library/activation")
WAIT = 6
GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"


def build(work, name):
    for tree in (Path("src") / name, PROBES / name):
        shutil.copytree(ROOT / tree, work / tree, ignore=shutil.ignore_patterns("bin", "obj", ".blood"))
    project = work / PROBES / name
    if name == "blood":
        (work / "workspace.blood").write_text(
            f'Workspace {{ members: ["src/blood", "{PROBES}/blood"] }}\n')
        binary = work / "activation"
        subprocess.run(["blood", "build", "-o", binary], cwd=project, check=True, timeout=300)
        return [binary]
    shutil.copy(ROOT / "global.json", work)
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers", "-v:q"],
                   cwd=project, check=True, timeout=180)
    command = ["dotnet", project / "bin/Release/net11.0/Activation.dll"]
    subprocess.run([*command, "--check"], cwd=work, check=True, timeout=60)
    return command


@dataclass(frozen=True)
class Probe:
    command: list
    native: bool = False
    stream: bool = False

    def argv(self, fd, label, expire=False, empty=False):
        args = [*self.command, str(fd), label]
        if expire:
            args.append("expire")
        if empty:
            args.append("empty")
        if self.stream:
            args.append("stream")
        return args


class ListenerShutdown(RuntimeError):
    pass


def check_listener(listener):
    # The child's duplicate and our descriptor share O_NONBLOCK and the
    # listening state. Python's cached getblocking() misses changes by a child.
    if os.get_blocking(listener.fileno()):
        raise ValueError("worker cleared O_NONBLOCK on the shared listener")
    if not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
        raise ListenerShutdown("worker shut down the shared listener (SO_ACCEPTCONN=0)")


class Worker:
    def __init__(self, stack, listener, probe, label, *, expire=False, empty=False):
        fd = listener.fileno()
        self.label, self.listener, self.probe = label, listener, probe
        self.child = subprocess.Popen(probe.argv(fd, label, expire, empty), pass_fds=[fd], bufsize=0,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        stack.callback(self.close)
        self.expect(b"ready\n")
        check_listener(listener)

    def expect(self, event):
        for byte in event:
            if not select.select([self.child.stdout], [], [], WAIT)[0]:
                raise TimeoutError(f"{self.label} waiting for {event!r}")
            if self.child.stdout.read(1) != bytes([byte]):
                raise ValueError(f"{self.label} expected {event!r}, exit={self.child.poll()}")

    def stop(self):
        self.child.stdin.write(b"stop\n")
        self.expect(b"draining\n")

    def joined(self, *, expired=False):
        self.expect(b"timedout\n" if expired else b"drained\n")
        if self.child.wait(timeout=WAIT) or self.child.stdout.read():
            raise ValueError(f"{self.label} did not exit cleanly")
        check_listener(self.listener)

    def close(self):
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait(timeout=WAIT)
        self.child.stdin.close()
        self.child.stdout.close()


def connect(stack, address, request):
    peer = stack.enter_context(socket.create_connection(address, WAIT))
    peer.sendall(request)
    return peer


def read_exact(peer, size):
    data = bytearray()
    while len(data) < size:
        part = peer.recv(size - len(data))
        if not part:
            raise EOFError(f"expected {size} bytes, got {data!r}")
        data.extend(part)
    return data


def receive(peer, expected, *, persistent=False):
    data = b""
    while part := peer.recv(4096):
        data += part
        if len(data) > 4096:
            raise ValueError("oversized response")
        if persistent and len(data.partition(b"\r\n\r\n")[2]) >= len(expected):
            break
    if not persistent:
        peer.close()
    if not data:
        raise EOFError("no response")
    head, _, body = data.partition(b"\r\n\r\n")
    status, *fields = head.lower().split(b"\r\n")
    lengths = [f for f in fields if f.startswith(b"content-length:")]
    if (not status.startswith(b"http/1.1 200 ") or (b"connection: close" in fields) == persistent
            or any(f.startswith(b"transfer-encoding:") for f in fields)
            or lengths != [f"content-length: {len(expected)}".encode()] or body != expected):
        raise ValueError(f"expected {expected!r}, persistent={persistent}, got {data!r}")


GET = b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"
KEEP = b"GET / HTTP/1.1\r\nHost: a\r\n\r\n"
POST = (b"POST / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n"
        b"Expect: 100-continue\r\nContent-Length: 3\r\n\r\n")


def admitted(stack, address, old):
    if old.probe.native:
        # An idle slot must not be displaced when no client is waiting.
        # Reuse the very same connection for the admitted request.
        active = connect(stack, address, KEEP)
        receive(active, old.label.encode(), persistent=True)
        time.sleep(.25)
        active.sendall(POST)
    else:
        active = connect(stack, address, POST)
    if read_exact(active, len(GRANT)) != GRANT:
        raise ValueError("expected an admitted POST")
    return active


def supervisor_accept(stack, listener):
    # No pending accept from a retired worker may take another client.
    fresh = connect(stack, listener.getsockname(), GET)
    if not select.select([listener], [], [], WAIT)[0]:
        raise TimeoutError("no connection left for the supervisor")
    peer, _ = listener.accept()
    with peer:
        peer.settimeout(WAIT)
        if read_exact(peer, len(GET)) != GET:
            raise ValueError("supervisor lost the final GET")
    if fresh.recv(1):
        raise ValueError("unexpected response after stop")


def rollout(commands, *, overlap, drop=False, pause=False):
    # Keep one kernel socket for A -> B -> A. Each connection is opened once.
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0), backlog=16))
        listener.setblocking(False)
        address = listener.getsockname()
        old = Worker(stack, listener, commands[0], "A")
        for command, label in ((commands[1], "B"), (commands[0], "A")):
            active = admitted(stack, address, old)
            queued = connect(stack, address, GET)
            # #393. A paused POST can yield its worker while retaining a slot.
            # Exercise that schedule separately from the immediate stop.
            if pause and select.select([queued], [], [], .25)[0]:
                raise ValueError("queued GET received data or EOF before stop")
            if not select.select([listener], [], [], 0)[0]:
                raise ValueError("GET missing from the accept queue before stop")
            old.stop()
            if not select.select([listener], [], [], 0)[0]:
                raise ValueError("GET missing from the accept queue after stop")
            if drop:
                # Model control: consume the queued connection, leaving the
                # port open and all subsequent requests able to succeed.
                discarded, _ = listener.accept()
                discarded.close()

            def drain():
                active.sendall(b"abc")
                receive(active, old.label.encode() + b"abc")
                old.joined()

            if not overlap:
                drain()
            # Even with no accepting process, the supervisor owns the queue.
            gap = connect(stack, address, GET)
            new = Worker(stack, listener, command, label)
            try:
                receive(queued, label.encode())
            except (ConnectionResetError, EOFError):
                if not drop:
                    raise
            else:
                if drop:
                    raise ValueError("the discarded connection answered")
            receive(gap, label.encode())
            if overlap:
                drain()
            receive(connect(stack, address, GET), label.encode())
            old = new
        old.stop()
        old.joined()
        supervisor_accept(stack, listener)


def idle_listener(probe):
    # No connection was ever offered. Even a one-nanosecond grace cannot
    # expire an exchange here. Serving still joins every waiting acceptor.
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        old = Worker(stack, listener, probe, "A", empty=True)
        time.sleep(.025)
        old.stop()
        old.joined()
        supervisor_accept(stack, listener)


def idle_replacement(probe):
    # Preserve the single-slot pressure policy for an adopted listener.
    # This schedule needs the opposite branch to the warm POST in admitted().
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        address = listener.getsockname()
        old = Worker(stack, listener, probe, "A")
        idle = connect(stack, address, KEEP)
        receive(idle, b"A", persistent=True)
        receive(connect(stack, address, GET), b"A")
        if idle.recv(1):
            raise ValueError("unexpected response on a displaced connection")
        old.stop()
        old.joined()
        supervisor_accept(stack, listener)


def expire_upload(probe):
    # Separate the two ownership boundaries. Expiry interrupts the admitted
    # POST, but a queued GET still belongs to the supervisor.
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0), backlog=16))
        listener.setblocking(False)
        address = listener.getsockname()
        old = Worker(stack, listener, probe, "A", expire=True)
        active = admitted(stack, address, old)
        queued = connect(stack, address, GET)
        begin = time.monotonic()
        old.stop()
        old.joined(expired=True)
        if time.monotonic() - begin < .14:
            raise ValueError("worker reported expiry before the 150 ms grace interval")
        try:
            if active.recv(1):
                raise ValueError("expired POST received response bytes after Continue")
        except ConnectionResetError:
            pass
        gap = connect(stack, address, GET)
        new = Worker(stack, listener, probe, "B")
        receive(queued, b"B")
        receive(gap, b"B")
        receive(connect(stack, address, GET), b"B")
        new.stop()
        new.joined()
        supervisor_accept(stack, listener)


def reject_blocking(probe):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        fd = listener.fileno()
        result = subprocess.run(probe.argv(fd, "A"), pass_fds=[fd], input=b"stop\n",
                                capture_output=True, timeout=WAIT)
        if result.returncode <= 0 or result.stdout:
            raise ValueError(f"blocking listener must be rejected before ready: {result!r}")
        if not os.get_blocking(fd) or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
            raise ValueError("rejecting a blocking listener changed the supervisor's socket")


def build_control(base, graph_file):
    """Make an inherited server shut down the supervisor's queue on stop."""
    from rattle_probe import PROJECT, build, prepare, replace

    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = json.loads(graph_file.read_text()) if graph_file else plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
        work = Path(tmp)
        prepare(work, base.resolve(strict=True) if base
                else (PROJECT / "bazel-out").resolve(strict=True).parent)
        # As in the worker recovery control, reuse the proved handler probe
        # target with the test's own main in a disposable source tree.
        (work / "checks").mkdir()
        shutil.copyfile(PROJECT / "checks/activation.rs", work / "checks/handler.rs")
        path = work / "src/shutdown.rs"
        path.write_text(replace(path.read_text(), "let listener = if inherited { None } else {",
                                "let listener = if false { None } else {"))
        broken_control(build(work, graph))


def broken_control(path):
    # A worker can report a clean drain after shutdown(SHUT_RD) destroyed
    # the shared queue. Only that specific kernel state counts as detection.
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        old = Worker(stack, listener, Probe([path], native=True), "A")
        old.stop()
        try:
            old.joined()
        except ListenerShutdown as error:
            print(f"rattle negative control caught: {error}", flush=True)
            return
        raise ValueError("altered Rattle build retained SO_ACCEPTCONN, shared shutdown control escaped")


def restart_batches(command, pairs):
    # The old process exits before connect. Only the supervisor remains.
    # Queue fewer than backlog connections and give each POST a unique body.
    with ExitStack() as host:
        listener = host.enter_context(socket.create_server(("127.0.0.1", 0), backlog=16))
        listener.setblocking(False)
        address = listener.getsockname()
        with ExitStack() as initial:
            old = Worker(initial, listener, command, "A")
            receive(connect(initial, address, GET), b"A")
            old.stop()
            old.joined()
        served = 0
        for turn in range(2 * pairs):
            with ExitStack() as clients:
                pending = []
                for index in range(8):
                    body = f"{turn}:{index}".encode() if index % 2 else b""
                    request = GET
                    if body:
                        request = (b"POST / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n"
                                   b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
                    pending.append((connect(clients, address, request), body))
                label = "A" if turn % 2 else "B"
                new = Worker(clients, listener, command, label)
                for peer, body in pending:
                    receive(peer, label.encode() + body)
                    served += 1
                new.stop()
                new.joined()
        return served


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("blood", "csharp", "rattle"))
    parser.add_argument("--rattle", type=Path, metavar="PATH", help="include a native buffered and streaming adapter")
    control = parser.add_mutually_exclusive_group()
    control.add_argument("--build-control", action="store_true", help="build and detect a native shared-shutdown regression")
    parser.add_argument("--rattle-base", type=Path, help="existing native execution root for --build-control")
    parser.add_argument("--rattle-graph", type=Path, help="matching aquery JSON for --build-control")
    control.add_argument("--broken-rattle", type=Path, metavar="PATH", help="require detection of shared listener shutdown")
    parser.add_argument("--pairs", type=int, default=10, help="extra same-build A-B-A restart pairs per library")
    args = parser.parse_args()
    if args.pairs < 0:
        parser.error("--pairs must be nonnegative")
    if args.only == "rattle" and not args.rattle:
        parser.error("--only rattle requires --rattle PATH")
    if args.rattle and args.only not in (None, "rattle"):
        parser.error("--rattle cannot be used when selecting only another library")
    if (args.broken_rattle or args.build_control) and not args.rattle:
        parser.error("a control requires the unaltered --rattle PATH")
    with tempfile.TemporaryDirectory() as tmp:
        apps = {name: Probe(build(Path(tmp) / name, name)) for name in ("blood", "csharp")
                if not args.only or args.only == name}
        if args.rattle:
            command = [args.rattle.resolve(strict=True)]
            apps["rattle"] = Probe(command, native=True)
            apps["rattle-stream"] = Probe(command, native=True, stream=True)
        for left, first in apps.items():
            if first.native:
                reject_blocking(first)
                idle_listener(first)
                idle_replacement(first)
                print(f"{left}: empty listener drained and an idle peer yielded its slot", flush=True)
                expire_upload(first)
                print(f"{left}: blocking listener rejected, expired POST closed, queued GET preserved", flush=True)
            for right, second in apps.items():
                for overlap in (False, True):
                    rollout((first, second), overlap=overlap)
                    print(f"{left} A -> {right} B -> {left} A, overlap={overlap}, all requests served", flush=True)
            rollout((first, first), overlap=True, pause=True)
            print(f"{left}: queued GET remained pending across delayed stop", flush=True)
            rollout((first, first), overlap=True, drop=True)
            print(f"{left}: queued GET lost in control, active POST and subsequent GETs still served", flush=True)
            if args.pairs:
                count = restart_batches(first, args.pairs)
                print(f"{left}: {2 * args.pairs} same-build swaps, {count} gap connections served, "
                      "0 refused, 0 retries", flush=True)
        if args.broken_rattle:
            broken_control(args.broken_rattle.resolve(strict=True))
    if args.build_control:
        build_control(args.rattle_base, args.rattle_graph)
