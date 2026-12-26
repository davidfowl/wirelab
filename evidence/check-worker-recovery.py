"""Isolated loopback recovery probes for Blood and native Rattle on Linux."""
import argparse
from contextlib import ExitStack, contextmanager
import hashlib
import json
from pathlib import Path
import resource
from runpy import run_path
import select
import shutil
import signal
import socket
import subprocess
import tempfile
import time

from rattle_probe import PROJECT, ROOT, build, prepare, replace

FIXTURES = ROOT / "tests/library/worker_recovery"
SLOTS = 4
WAIT = 5
GRANT = b"HTTP/1.1 100 Continue\r\n\r\n"


@contextmanager
def server(binary, address, mode):
    with tempfile.TemporaryFile() as errors:
        child = subprocess.Popen([binary, str(address[1]), mode], stderr=errors)
        try:
            yield child, errors
        finally:
            child.kill()
            child.wait(timeout=WAIT)


def opener(address, path):
    # Do not spend the first worker on a readiness connection. A negative
    # control retires exactly one worker after its first exchange.
    until = time.monotonic() + WAIT
    while True:
        try:
            peer = socket.create_connection(address, WAIT)
            break
        except ConnectionRefusedError:
            if time.monotonic() >= until:
                raise
            time.sleep(0.01)
    peer.sendall(b"POST %s HTTP/1.1\r\nHost: a\r\nConnection: close\r\n"
                 b"Content-Length: 1\r\nExpect: 100-continue\r\n\r\n" % path)
    return peer


def grant(peer):
    data = b""
    while len(data) < len(GRANT):
        part = peer.recv(len(GRANT) - len(data))
        if not part:
            break
        data += part
    if data != GRANT:
        raise AssertionError(f"expected 100 Continue, received {data!r}")


def finish(peer, byte, partial=False):
    peer.sendall(byte)
    data = b""
    while block := peer.recv(4096):
        data += block
        if len(data) > 4096:
            raise AssertionError("oversized probe reply")
    head, _, body = data.partition(b"\r\n\r\n")
    status, *fields = head.split(b"\r\n")
    lengths = [field for field in fields if field.lower().startswith(b"content-length:")]
    wanted = b"Content-Length: 2" if partial else b"Content-Length: 1"
    if (not status.startswith(b"HTTP/1.1 200 ") or lengths != [wanted] or
            body != (b"x" if partial else byte)):
        raise AssertionError(f"unexpected response {data!r}")


def wave(address, *, partial=False):
    with ExitStack() as stack:
        peers = []
        simultaneous = SLOTS
        for i in range(SLOTS):
            peer = stack.enter_context(opener(address, b"/partial" if partial else b"/"))
            if i == SLOTS - 1 and not select.select([peer], [], [], WAIT)[0]:
                # Confirm the queue can still advance. A hung listener or
                # process exit is a different failure and must fail the test.
                simultaneous -= 1
                finish(peers.pop(0), b"0")
            grant(peer)
            peers.append(peer)
        for i, peer in enumerate(peers):
            finish(peer, bytes([65 + i]), partial)
        return simultaneous


def check(name, binary, *, altered):
    with socket.create_server(("127.0.0.1", 0)) as free:
        address = free.getsockname()
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    print(f"{name} {'altered' if altered else 'original'} SHA-256 {digest}", flush=True)
    if not altered:
        # Only this disposable child is configured to trap. A status alone
        # could reflect a failed startup. Require admission and a diagnostic.
        with server(binary, address, "fatal") as (child, errors):
            with opener(address, b"/") as peer:
                grant(peer)
                peer.sendall(b"!")
                if peer.recv(1):
                    raise AssertionError("unexpected bytes from failed handler")
            code = child.wait(timeout=WAIT)
            errors.seek(0)
            message = errors.read()
            wanted, marker = FATAL[name]
            if code != wanted or marker not in message:
                raise AssertionError((name, code, message[:300]))
            print(f"worker failure exited {code}, restarting on the same port", flush=True)
    with server(binary, address, "normal") as (child, _):
        if wave(address, partial=True) != SLOTS:
            raise AssertionError("partial worker pool before any producer failed")
        slots = wave(address)
        if slots != SLOTS - int(altered):
            raise AssertionError(f"{slots} simultaneous grants after producer failures, altered={altered}")
        if child.poll() is not None:
            raise AssertionError("worker failure ended the listener")
        if altered:
            print("detected one lost worker: three grants, fourth waited for release", flush=True)
        else:
            print("four simultaneous grants after restart and four after producer failures", flush=True)


FATAL = {"Blood": (101, b"assertion_failed in checks:checks.wire_Handler_for_Probe"),
         "Native Rattle": (-signal.SIGILL, b"worker recovery test")}


def blood(work, altered):
    for part in ("src/blood", "tests/library/worker_recovery"):
        shutil.copytree(ROOT / part, work / part, ignore=shutil.ignore_patterns(".*", "checks"))
    (work / "workspace.blood").write_text(
        'Workspace { members: ["src/blood", "tests/library/worker_recovery"] }\n')
    if altered:
        path = work / "src/blood/shutdown.blood"
        site = "if !control.is_cancelled() { finish_output(peer, options.drain_timeout_ms) ?? () }"
        path.write_text(replace(path.read_text(), site, site + "\n        if index == 0 { return }"))
    probe = work / "probe"
    subprocess.run(["blood", "build", "-o", probe], cwd=work / "tests/library/worker_recovery",
                   check=True, timeout=300)
    return probe


def rattle(work, altered, base, graph):
    prepare(work, base)
    (work / "checks").mkdir()
    shutil.copy(FIXTURES / "handler.rs", work / "checks")
    if altered:
        path = work / "src/room.rs"
        # Give the place back first. Retiring earlier would leak it and
        # measure a lost reservation as well as a lost worker.
        site = "            next = self.leave(index, listener);\n"
        path.write_text(replace(path.read_text(), site, site + "            if index == 0 && next.is_none() { return; }\n"))
    return build(work, graph)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("blood", "rattle"))
    parser.add_argument("--rattle-base", type=Path, default=(PROJECT / "bazel-out").resolve().parent,
                        help="existing Bazel execution root with native dependencies")
    parser.add_argument("--rattle-graph", type=Path, help="matching aquery JSON for a cached execution root")
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if args.only != "rattle":
        for altered in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                check("Blood", blood(Path(tmp), altered), altered=altered)
    if args.only != "blood":
        plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
        graph = json.loads(args.rattle_graph.read_text()) if args.rattle_graph else plan["query"](PROJECT)
        plan["audit"](graph, PROJECT)
        for altered in (False, True):
            with tempfile.TemporaryDirectory(dir=ROOT.parent / "scratch") as tmp:
                probe = rattle(Path(tmp), altered, args.rattle_base.resolve(), graph)
                check("Native Rattle", probe, altered=altered)
