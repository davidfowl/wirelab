"""Exercise actual Linux thread refusal on a disposable Blood listener process."""
from contextlib import ExitStack
import os
from pathlib import Path
import resource
import signal
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

from bench.rollout.first_request.live import pending
from bench.rollout.overlap.run import Host, Peer, WAIT, timeout
from bench.rollout.receipts.replay import require
from comparison.boundary.run import receive
from .check import Child, HOLD_MS, NORMAL_MS, build

# Report the tracee PID, then replace this process with the native host.
# Popen.pid belongs to strace. Only the host gets a lower soft limit.
EXEC = "import os, sys; print(os.getpid(), flush=True); os.execv(sys.argv[1], sys.argv[1:])"


def calls(directory):
    # One file per thread keeps concurrent calls on separate lines.
    for path in directory.glob("calls.*"):
        yield from path.read_text().splitlines()


def refused(directory):
    return sum(line.startswith(("clone(", "clone3(")) and "CLONE_THREAD" in line
               and "= -1 EAGAIN" in line for line in calls(directory))


def attempted_accept(directory):
    return any(line.startswith(("accept(", "accept4(")) for line in calls(directory))


class Traced(Host):
    def __init__(self, stack, binary, listener, phase, workers, directory, extra):
        self.who = phase
        fd = listener.fileno()
        inherited = [fd]
        if extra:
            inherited.append(stack.enter_context(listener.dup()).fileno())
        self.proc = stack.enter_context(subprocess.Popen(
            ["strace", "--kill-on-exit", "-ff", "-qq", "-e", "trace=clone,clone3,accept,accept4",
             "-o", directory / "calls", sys.executable, "-B", "-c", EXEC,
             binary, str(fd), str(workers), str(HOLD_MS), phase],
            pass_fds=inherited, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
        stack.callback(self.abort)
        self.pid = int(self.proc.stdout.readline())
        self.process = Path(f"/proc/{self.pid}")
        key, value = self.proc.stdout.readline().split()
        require(key == "capacity" and int(value) >= 2 * (workers + 1), "insufficient initial capacity")
        require((self.process / "exe").samefile(binary), "unexpected host")
        self.socket = os.readlink(f"/proc/self/fd/{fd}")
        require(os.readlink(self.process / "fd" / str(fd)) == self.socket, "missing inherited socket")

    def holds_listener(self):
        # After join the host is waiting for our exit command. Runtime
        # descriptors can still close between directory listing and readlink.
        for path in (self.process / "fd").iterdir():
            try:
                if os.readlink(path) == self.socket:
                    return True
            except FileNotFoundError:
                continue
        return False

    def finish(self):
        self.send("exit")
        require(self.proc.wait(timeout=WAIT) == 0 and not self.proc.stdout.read(), "unexpected exit")


def trial(binary, phase, workers, deny, extra=False):
    with ExitStack() as stack:
        directory = Path(stack.enter_context(TemporaryDirectory()))
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        peer = Peer(stack, listener.getsockname())
        peer.sock.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
        require(pending(listener) == 1, "GET not queued")
        host = Traced(stack, binary, listener, phase, workers, directory, extra)
        require(not refused(directory), "thread refusal before launch")
        if deny:
            _, hard = resource.prlimit(host.pid, resource.RLIMIT_NPROC)
            resource.prlimit(host.pid, resource.RLIMIT_NPROC, (0, hard))
        start = monotonic()
        host.send("launch")
        host.expect("waiting")
        host.send("bound")
        if deny:
            host.expect("failed")
            require(refused(directory) > 0, "no Linux thread refusal by the startup decision")
            if phase == "listener":
                require(monotonic() - start >= HOLD_MS / 1000, "early startup expiry")
            require(pending(listener) == 1, "accepted before reporting failure")
            outcome = "invalid" if phase == "host" else "expired"
            host.expect(f"joined false false 0 {outcome}")
            require(pending(listener) == 1, "lost the GET at join")
            still_open = host.holds_listener()
            host.finish()
            require(not attempted_accept(directory), "failed host entered accept")
            require(not still_open, "listener still open after join")
            server = Child(stack, binary, listener, workers, NORMAL_MS)
            server.send("bound")
        else:
            server = host
        server.expect("ready")
        receive(peer.stream, 200, b"ok")
        peer.close()
        server.send("prepare")
        server.expect("prepared")
        server.send("stop")
        if deny:
            server.joined("true true 1 drained")
        else:
            host.expect("joined true true 1 drained")
            host.finish()
            require(not refused(directory), "unexpected baseline thread refusal")
            require(attempted_accept(directory), "missing accept in successful trace")
        require(pending(listener) == 0, "unserved GET")
        print(phase, f"workers={workers}", f"refusals={refused(directory)}",
              "replacement" if deny else "original", "served the queued GET")


def run(binary):
    if not __debug__ or sys.platform != "linux" or os.getuid() == 0:
        raise RuntimeError("run with Python assertions as a non-root Linux user")
    signal.signal(signal.SIGALRM, timeout)
    before = resource.getrlimit(resource.RLIMIT_NPROC)
    signal.alarm(4 * WAIT)
    try:
        for phase in ("host", "listener"):
            for workers in (1, 3, 8):
                trial(binary, phase, workers, False)
                trial(binary, phase, workers, True)
        try:
            trial(binary, "listener", 3, True, extra=True)
        except ValueError as error:
            if str(error) != "listener still open after join":
                raise
            print("Caught a second inherited listener descriptor before exit")
        else:
            raise AssertionError("missed the spare listener")
        require(resource.getrlimit(resource.RLIMIT_NPROC) == before, "parent limit changed")
    finally:
        signal.alarm(0)


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        run(build(Path(tmp) / "normal", "normal"))
