"""Exercise real Linux stack reservation failures in verdict-matched servers."""
import argparse
from pathlib import Path
import re
import select
import socket
import subprocess
import tempfile
import time

from conformance.run import HOST, TIMEOUT, child, equal, fetch, reply
from tests.interop import port_lock, server
from tests.library.consumers import HELLO
from tests.library.handlers import APPS

ROOT = Path(__file__).resolve().parents[2]
SLOTS = 8
TRACE = ["strace", "-f", "-e", "trace=listen,clone,clone3,mmap,accept,accept4,epoll_wait,"
         "epoll_create1,eventfd2,epoll_ctl,fcntl,exit,exit_group"]
ACCEPT = re.compile(r"^(\d+)\s+(?:accept4?|epoll_wait)\(", re.M)
STACK = re.compile(r"mmap\(NULL, (\d+), .*MAP_STACK.*\)\s+= (\S+)")


def calibrate(command, log):
    # -D keeps the native server as our own child. With no incoming traffic,
    # all eight workers must be waiting before we sample the footprint.
    args = [*TRACE, "-D", "-o", str(log), *command, "0"]
    with child(args, 0) as proc:
        deadline = time.monotonic() + TIMEOUT
        while True:
            trace = log.read_text() if log.exists() else ""
            if len(set(ACCEPT.findall(trace))) == SLOTS:
                break
            if proc.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError("could not observe all accept loops\n" + trace[-1000:])
            time.sleep(.01)
        status = Path(f"/proc/{proc.pid}/status").read_text()
        size = int(re.search(r"VmSize:\s+(\d+) kB", status)[1]) * 1024
        stacks = [int(n) for n, result in STACK.findall(trace) if result.startswith("0x")]
        equal(len(stacks), SLOTS, "native worker stack count")
        equal(len(set(stacks)), 1, "distinct worker stack sizes")
        return size - sum(stacks), stacks[0]


def verify_room(trace, graceful):
    # The listener binds before the pool is built. Both modes allocate a
    # poll set and a wakeup descriptor. Graceful also duplicates the listener.
    listener = re.search(r"^\d+\s+listen\((\d+), .*\)\s+= 0", trace, re.M)
    if not listener:
        raise ValueError("missing listen")
    fd = listener[1]
    setup = trace[listener.end():]
    for call in ("epoll_create1", "eventfd2"):
        equal(len(re.findall(rf"^\d+\s+{call}\(.*\)\s+= \d+", setup, re.M)), 1, call)
    duplicate = rf"^\d+\s+fcntl\({fd}, F_DUPFD_CLOEXEC, .*\)\s+= (\d+)"
    copies = re.findall(duplicate, setup, re.M)
    equal(len(copies), int(graceful), "listener copies")
    for socket_fd in [fd, *copies]:
        if re.search(rf"epoll_ctl\(\d+, EPOLL_CTL_ADD, {socket_fd},", setup):
            raise ValueError("watched listener before full startup")


def verify_handback(pid):
    # The test starts the host with only stdin/out/err. Once workers
    # retire, any remaining descriptor is visible without racing exit.
    descriptors = {int(p.name) for p in (Path("/proc") / pid / "fd").iterdir()}
    equal(descriptors, {0, 1, 2}, "descriptors after join")
    return len(descriptors - {0, 1, 2})


def fail(command, port, launched, limit, log):
    # Limit only this child. Leave half a stack for runtime bookkeeping.
    args = [*TRACE, "--kill-on-exit", "-o", str(log), "prlimit",
            f"--as={limit}", "--core=0", "--", *command, str(port)]
    with port_lock(port), child(args, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE) as proc, proc.stdin, proc.stderr:
        if not select.select([proc.stdout], [], [], TIMEOUT)[0]:
            raise TimeoutError(f"worker pool stuck after {launched} launches")
        equal(proc.stdout.readline(), b"returned\n", "host saw library error")
        marks = ["returned"]
        trace = log.read_text()
        listener = re.search(r"^(\d+)\s+listen\(.*\)\s+= 0", trace, re.M)
        if not listener or not re.search(r"MAP_STACK.*\)\s+= -1 ENOMEM", trace[listener.end():]):
            raise RuntimeError("expected a stack allocation failure after listen")
        # Rattle joins the callback and thread-local cleanup. Linux can
        # still be retiring the task. Do not let process exit do that work.
        pid = listener[1]
        tasks = Path("/proc") / pid / "task"
        deadline = time.monotonic() + TIMEOUT
        while (alive := {t.name for t in tasks.iterdir()}) != {pid}:
            if time.monotonic() >= deadline:
                raise TimeoutError("worker remained alive after startup failure")
            time.sleep(.005)
        marks.append(f"children({len(alive - {pid})})")
        marks.append(f"resources({verify_handback(pid)})")
        with socket.socket() as retry:
            retry.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            retry.bind((HOST, port))
            retry.listen()
            marks.append("rebound")
        proc.stdin.write(b"exit\n")
        proc.stdin.flush()
        equal(proc.wait(TIMEOUT), 1, "host error exit")
        marks.append("exited")
        error = proc.stderr.read()
        if b"code: 11," not in error:
            raise RuntimeError(f"expected EAGAIN after {launched} workers, got {error!r}")
    trace = log.read_text()
    verify_trace(trace, launched)
    verify_room(trace, command[-1] == "graceful")
    return marks


def verify_trace(trace, launched):
    stacks = [result for _, result in STACK.findall(trace)]
    equal(sum(result.startswith("0x") for result in stacks), launched, "successful stacks")
    spawned = set(re.findall(r"clone3?\(.*CLONE_THREAD.*\)\s+= (\d+)", trace))
    equal(len(spawned), launched, "created worker count")
    equal(ACCEPT.findall(trace), [], "accept before full startup")
    # strace can print the closing parenthesis on a resumed line.
    before, marker, _ = trace.partition("exit_group(1")
    equal(marker, "exit_group(1", "process error exit")
    equal(set(re.findall(r"^(\d+)\s+exit\(0\b", before, re.M)), spawned, "child exits")


def restart(command, port, graceful):
    with server([*command, str(port)], port) as proc:
        with socket.create_connection((HOST, port), TIMEOUT) as peer, peer.makefile("rb") as reader:
            peer.sendall(fetch(b"/", close=True))
            reply(reader, {"status": 200, "length": len(HELLO)}, HELLO)
            equal(reader.read(1), b"", "restart EOF")
        if graceful:
            equal(proc.wait(TIMEOUT), 0, "graceful control exit")


def judge(mode, observations, work):
    # Number the observations in order. Their separation is not wall time.
    trace = Path(work) / "startup.trace"
    with trace.open("w") as out:
        for launched, marks in enumerate(observations):
            print(f'trace "{mode} after {launched} launches"', file=out)
            print("  from scenario 1 seed 0\n  expect holds", file=out)
            for index, mark in enumerate(marks):
                print(f"  {mark} {index}", file=out)
    subprocess.run([ROOT / "vigil/bin/vigil", "judge", ROOT / "spec/vigil/rattle_startup.vigil", trace],
                   check=True, timeout=30)


def check(graceful, *, vigil=False):
    command, port = APPS["rattle"]
    binary = Path(command[0])
    if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
        raise RuntimeError(f"{binary} differs from its native verdict")
    mode = "graceful" if graceful else "ordinary"
    command = [*command, "--startup", mode]
    with tempfile.TemporaryDirectory() as work:
        base, stack = calibrate(command, Path(work) / "calibration")
        observations = []
        for launched in range(SLOTS):
            limit = base + launched * stack + stack // 2
            observations.append(fail(command, port, launched, limit, Path(work) / "failure"))
            restart(command, port, graceful)
        if vigil:
            judge(mode, observations, work)
        print(f"{mode} passed {SLOTS} launch failures and same-port restarts, stack {stack} bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judge", action="store_true", help="judge live handback marks with Vigil")
    args = parser.parse_args()
    check(False, vigil=args.judge)
    check(True, vigil=args.judge)
