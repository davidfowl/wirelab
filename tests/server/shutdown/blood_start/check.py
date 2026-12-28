"""Keep one client queued until every Blood serving task enters or startup fails."""
from contextlib import ExitStack
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
from time import monotonic

from bench.rollout.first_request.live import pending
from bench.rollout.overlap.run import Host, Peer, WAIT, timeout
from bench.rollout.receipts.replay import require
from comparison.boundary.run import receive

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
APP = HERE.relative_to(ROOT)
NORMAL_MS = 5000
HOLD_MS = 250


def changed(text, before, after):
    require(text.count(before) == 1, f"expected one {before}")
    return text.replace(before, after)


def hold(text):
    # Missing guard with two workers, missing last worker with one or three.
    # Hold until a decision, then join late. No artificial scheduling delay.
    guard = "if control.enter(options.workers) { guard_watch"
    worker = "if !control.enter(options.workers) { return }"
    field = "priv once: std.sync.Semaphore,"
    text = changed(text, field, field + "\n    held: std.sync.WaitFlag = std.sync.WaitFlag.new(),")
    wait = "control.held.notify_all(); let _ = control.bound.wait_cancel(.None)"
    text = changed(text, guard,
                   f"if options.workers == 2 {{ {wait} }}\n            " + guard)
    return changed(text, worker,
                   f"if options.workers != 2 && index + 1 == options.workers.to_u64() {{ {wait} }}\n    " + worker)


def build(work, mode):
    for folder in (Path("src/blood"), APP):
        shutil.copytree(ROOT / folder, work / folder,
                        ignore=shutil.ignore_patterns(".blood", "bin", "__pycache__"))
    (work / "workspace.blood").write_text(f'Workspace {{ members: ["src/blood", "{APP}"] }}\n')
    path = work / "src/blood/shutdown.blood"
    if mode != "normal":
        fixture = work / APP / "host.blood"
        start = "ok = supervise("
        fixture.write_text(changed(fixture.read_text(), start,
                                   "let _ = control.held.wait_cancel(.None)\n            " + start))
        text = hold(path.read_text())
        if mode == "early":
            text = changed(text, "fetch_add(1, .SeqCst) == workers.to_u64()",
                           "fetch_add(1, .SeqCst) + 1 == workers.to_u64()")
        path.write_text(text)
    binary = work / "host"
    subprocess.run(["blood", "build", "-o", binary], cwd=work / APP, check=True, timeout=300)
    return binary


class Child(Host):
    def __init__(self, stack, binary, listener, workers, interval):
        self.who = binary.parent.name
        fd = listener.fileno()
        self.proc = stack.enter_context(subprocess.Popen(
            [binary, str(fd), str(workers), str(interval)], pass_fds=(fd,),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
        stack.callback(self.abort)
        self.expect("waiting")

    def joined(self, result):
        self.expect("joined " + result)
        require(self.proc.wait(timeout=WAIT) == 0 and not self.proc.stdout.read(), "unexpected exit")


def exercise(normal, first, workers, interval, expected, command="bound"):
    with ExitStack() as stack:
        listener = stack.enter_context(socket.create_server(("127.0.0.1", 0)))
        listener.setblocking(False)
        client = Peer(stack, listener.getsockname())
        client.sock.sendall(b"GET / HTTP/1.1\r\nHost: a\r\n\r\n")
        require(pending(listener) == 1, "no queued client")
        began = monotonic()
        host = Child(stack, first, listener, workers, interval)
        host.send(command)
        if expected:
            host.expect("failed")
            if expected == "expired":
                require(monotonic() - began >= interval / 1000, "early expiry")
            require(pending(listener) == 1, "consumed the GET before reporting failure")
            host.joined(f"false false 0 {expected}")
            require(pending(listener) == 1, "lost the GET while joining")
            host = Child(stack, normal, listener, 3, NORMAL_MS)
            host.send("bound")
        host.expect("ready")
        receive(client.stream, 200, b"ok")
        client.close()
        host.send("prepare")
        host.expect("prepared")
        host.send("stop")
        host.joined("true true 1 drained")
        require(pending(listener) == 0, "unserved client")
        print(workers, interval, command, expected or "started", "GET and drain passed")


def main():
    if not __debug__:
        raise RuntimeError("response checks require assertions")
    signal.signal(signal.SIGALRM, timeout)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        normal, held, early = [build(root / mode, mode) for mode in ("normal", "held", "early")]
        signal.alarm(4 * WAIT)
        try:
            for workers in (1, 2, 3, 8):
                exercise(normal, normal, workers, NORMAL_MS, None)
            for invalid in (0, 2147483648):
                exercise(normal, normal, 2, invalid, "error")
            for workers in (1, 2, 3):
                exercise(normal, held, workers, HOLD_MS, "expired")
                for cmd in ("stop", "prepare", "cancel"):
                    exercise(normal, held, workers, NORMAL_MS, "stopped", cmd)
            try:
                exercise(normal, early, 2, NORMAL_MS, "expired")
            except ValueError as error:
                if str(error) != "early: expected failed, got ready":
                    raise
                print("Caught early publication without the guard")
            else:
                raise AssertionError("missed early publication")
        finally:
            signal.alarm(0)


if __name__ == "__main__":
    main()
