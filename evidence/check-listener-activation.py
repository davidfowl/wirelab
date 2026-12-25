"""Exercise a supervisor-owned HTTP/1.1 accept queue across Linux processes."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import select
import shutil
import socket
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROBES = Path("tests/library/activation")
WAIT = 6
GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"


def build(work, name):
    for tree in (Path("src") / name, PROBES / name):
        shutil.copytree(ROOT / tree, work / tree, ignore=shutil.ignore_patterns("bin", "obj"))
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


class Worker:
    def __init__(self, stack, listener, command, label):
        fd = listener.fileno()
        self.label = label
        self.child = subprocess.Popen([*command, str(fd), label], pass_fds=[fd], bufsize=0,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        stack.callback(self.close)
        self.expect(b"ready\n")

    def expect(self, event):
        for byte in event:
            if not select.select([self.child.stdout], [], [], WAIT)[0]:
                raise TimeoutError(f"{self.label} waiting for {event!r}")
            if self.child.stdout.read(1) != bytes([byte]):
                raise ValueError(f"{self.label} expected {event!r}, exit={self.child.poll()}")

    def stop(self):
        self.child.stdin.write(b"stop\n")
        self.expect(b"draining\n")

    def joined(self):
        self.expect(b"drained\n")
        if self.child.wait(timeout=WAIT) or self.child.stdout.read():
            raise ValueError(f"{self.label} did not drain cleanly")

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


def receive(peer, expected):
    data = b""
    while part := peer.recv(4096):
        data += part
        if len(data) > 4096:
            raise ValueError("oversized response")
    peer.close()
    if not data:
        raise EOFError("no response")
    head, _, body = data.partition(b"\r\n\r\n")
    status, *fields = head.lower().split(b"\r\n")
    lengths = [f for f in fields if f.startswith(b"content-length:")]
    if (not status.startswith(b"http/1.1 200 ") or b"connection: close" not in fields
            or any(f.startswith(b"transfer-encoding:") for f in fields)
            or lengths != [f"content-length: {len(expected)}".encode()] or body != expected):
        raise ValueError(f"expected {expected!r} and EOF, got {data!r}")


GET = b"GET / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n"
POST = (b"POST / HTTP/1.1\r\nHost: a\r\nConnection: close\r\n"
        b"Expect: 100-continue\r\nContent-Length: 3\r\n\r\n")


def rollout(commands, *, overlap, drop=False):
    # Keep one kernel socket for A -> B -> A. Each connection is opened once.
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0), backlog=16))
        listener.setblocking(False)
        address = listener.getsockname()
        old = Worker(stack, listener, commands[0], "A")
        for command, label in ((commands[1], "B"), (commands[0], "A")):
            active = connect(stack, address, POST)
            if read_exact(active, len(GRANT)) != GRANT:
                raise ValueError("expected an admitted POST")
            queued = connect(stack, address, GET)
            old.stop()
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
            if os.get_blocking(listener.fileno()) or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
                raise ValueError("worker changed the shared listener")
            old = new
        old.stop()
        old.joined()
        # No pending accept from the retired worker may take another client.
        fresh = connect(stack, address, GET)
        if not select.select([listener], [], [], WAIT)[0]:
            raise TimeoutError("no connection left for the supervisor")
        peer, _ = listener.accept()
        with peer:
            peer.settimeout(WAIT)
            if read_exact(peer, len(GET)) != GET:
                raise ValueError("supervisor lost the final GET")
        if fresh.recv(1):
            raise ValueError("unexpected response after stop")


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
    parser.add_argument("--only", choices=("blood", "csharp"))
    parser.add_argument("--pairs", type=int, default=10, help="extra same-build A-B-A restart pairs per library")
    args = parser.parse_args()
    if args.pairs < 0:
        parser.error("--pairs must be nonnegative")
    with tempfile.TemporaryDirectory() as tmp:
        names = [args.only] if args.only else ["blood", "csharp"]
        apps = {name: build(Path(tmp) / name, name) for name in names}
        for left, first in apps.items():
            for right, second in apps.items():
                for overlap in (False, True):
                    rollout((first, second), overlap=overlap)
                    print(f"{left} A -> {right} B -> {left} A, overlap={overlap}, all requests served", flush=True)
            rollout((first, first), overlap=True, drop=True)
            print(f"{left}: queued GET lost in control, active POST and subsequent GETs still served", flush=True)
            if args.pairs:
                count = restart_batches(first, args.pairs)
                print(f"{left}: {2 * args.pairs} same-build swaps, {count} gap connections served, "
                      "0 refused, 0 retries", flush=True)
