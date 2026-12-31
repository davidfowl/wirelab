"""Quiet connections wait without a worker in Blood and Rattle (#270).

The listener under test has 8 workers. A client that sends part of a request
body keeps a worker busy, and eight of them leave nobody free. Rattle needs a
handler that reads the body itself for this. See
spec/CONNECTIONS.md, "Who waits for a quiet connection?"."""
from pathlib import Path
import resource
import signal
import socket
import subprocess
import sys
import tempfile
import time

from tests.interop import server
from tests.library.consumers import EXAMPLES, HELLO, request, response
from tests.library.idle_slots import SLOTS

WORKERS = SLOTS["rattle"]
GET = request(b"GET", b"/")
UPLOAD = request(b"POST", b"/echo", b"Content-Length: 5\r\n") + b"hello"
HEAD_SECONDS = 10
COMMANDS = {"blood": lambda port, *limit: ["tests/library/blood/checks", "--occupied", port, *limit],
            "rattle": lambda port, *limit: ["src/rattle/bazel-bin/handler_checks", "--occupied", port, *limit]}
# Threads besides the workers. Blood has its main thread and the watchdog.
OTHERS = {EXAMPLES["blood"][1]: 2, EXAMPLES["rattle"][1]: 1}


def connect(port):
    peer = socket.create_connection(("127.0.0.1", port), 5)
    peer.settimeout(5)
    return peer


def answered(peer, wait=5, data=HELLO):
    peer.settimeout(wait)
    with peer.makefile("rb") as reader:
        response(reader, 200, data)


def get(peer, wait=5):
    peer.sendall(GET)
    answered(peer, wait)


def occupy(port, count=WORKERS):
    """Hold workers with unfinished bodies, then let them see the bytes."""
    peers = [connect(port) for _ in range(count)]
    for peer in peers:
        peer.sendall(UPLOAD[:-3])
    time.sleep(.3)
    return peers


def release(peers):
    for peer in peers:
        peer.sendall(UPLOAD[-3:])
    for peer in peers:
        answered(peer, data=b"hello")


def closed(peer, wait):
    peer.settimeout(wait)
    return peer.recv(1) == b""


def close(peers):
    for peer in peers:
        peer.close()


def tasks(process):
    return len(list(Path(f"/proc/{process.pid}/task").iterdir()))


def descriptors(process):
    return len(list(Path(f"/proc/{process.pid}/fd").iterdir()))


def many(process, port):
    """Far more connections than workers, each served in turn, twice."""
    # The server accepts before all of its threads have started.
    time.sleep(.3)
    before, count = descriptors(process), 40 * WORKERS
    peers = [connect(port) for _ in range(count)]
    for _ in range(2):
        for peer in peers:
            get(peer)
    assert tasks(process) == WORKERS + OTHERS[port], f"{tasks(process)} threads for {count} connections"
    # None of them keeps a worker, so slow clients can have all but one.
    time.sleep(.3)
    # A worker that sees no other one free lets its client go. On a loaded
    # machine that could hide a server that keeps them. So serve some again
    # while other workers are free.
    for peer in peers[:WORKERS]:
        get(peer)
        time.sleep(.02)
    busy = occupy(port, WORKERS - 1)
    # Even that server could answer the few clients it kept. Ask more.
    for peer in peers[-2 * WORKERS:]:
        get(peer, 3)
    release(busy)
    close(busy)
    # The peers leave while nobody serves them.
    for index, peer in enumerate(peers):
        if index % 2:
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, b"\1\0\0\0\0\0\0\0")
        peer.close()
    limit = time.monotonic() + 2
    while descriptors(process) > before:
        assert time.monotonic() < limit, f"{descriptors(process) - before} descriptors left behind"
        time.sleep(.01)
    return f"{count} connections on {WORKERS} workers"


def last_worker(process, port):
    """One free worker serves every request that arrives at once."""
    peers = [connect(port) for _ in range(2 * WORKERS)]
    # Slow requests first, so that the listener expects more of them.
    release(first := occupy(port))
    busy = occupy(port, WORKERS - 1)
    for _ in range(3):
        for peer in peers:
            peer.sendall(GET)
        for peer in peers:
            answered(peer, 2)
    release(busy)
    close([*first, *busy, *peers])
    return f"{len(peers)} requests at once with one worker free"


def same_batch(process, port, rounds=8):
    """Requests that arrive with one that blocks go before a later one (#433)."""
    for _ in range(rounds):
        busy = occupy(port, WORKERS - 1)
        peers = [connect(port) for _ in range(WORKERS)]
        # Fast requests, so that one worker expects to serve a whole batch.
        for _ in range(30):
            for peer in peers:
                peer.sendall(GET)
            for peer in peers:
                answered(peer)
        blocks, later = connect(port), connect(port)
        time.sleep(.02)
        process.send_signal(signal.SIGSTOP)
        blocks.sendall(UPLOAD[:-3])
        for peer in peers:
            peer.sendall(GET)
        process.send_signal(signal.SIGCONT)
        time.sleep(.05)
        # Now nobody is free. This one would keep the next worker, too.
        later.sendall(UPLOAD[:-3])
        time.sleep(.05)
        release(busy[:1])
        for peer in peers:
            answered(peer, 2)
        release([*busy[1:], blocks, later])
        close([*busy, *peers, blocks, later])
    return f"{rounds * len(peers)} requests before later ones that block"


def paused(process, port):
    """Linux ends a read when the process stops and goes on. Nobody has left."""
    for _ in range(3):
        busy = occupy(port)
        process.send_signal(signal.SIGSTOP)
        time.sleep(.05)
        process.send_signal(signal.SIGCONT)
        time.sleep(.05)
        release(busy)
        close(busy)
    return f"{3 * WORKERS} uploads outlast a pause of the process"


def next_request(process, port):
    """Requests that follow the last reply at once, on many connections."""
    # Two sets, as before the limit rose to 1,000 (#350).
    for _ in range(2):
        peers = [connect(port) for _ in range(4)]
        for _ in range(25):
            for peer in peers:
                peer.sendall(GET)
            for peer in peers:
                answered(peer, 2)
                peer.sendall(GET)
            for peer in peers:
                answered(peer, 2)
        close(peers)
    return "400 requests right after a reply"


def quota(process, port, *, limit=1000):
    """The request limit counts across workers."""
    peer, count = connect(port), 0
    try:
        while count < 1100:
            get(peer)
            count += 1
            # Long enough to be handed over now and then.
            if count % 100 == 0:
                time.sleep(.15)
    except (AssertionError, OSError, ValueError):
        pass
    peer.close()
    # tests.library.consumers checks what the last reply says.
    assert limit - 1 <= count <= limit, f"{count} requests on one connection, limit {limit}"
    return f"{limit} requests, then a close"


def late_worker(process, port):
    """A request in time is served, however long it waits for a worker."""
    quiet = connect(port)
    get(quiet)
    started = time.monotonic()
    time.sleep(HEAD_SECONDS - 2)
    busy = occupy(port)
    quiet.sendall(GET)
    # Pass the quiet client's deadline before a worker is free.
    time.sleep(started + HEAD_SECONDS + .7 - time.monotonic())
    release(busy)
    answered(quiet)
    # The same connection still ends on time if nothing follows.
    began = time.monotonic()
    assert closed(quiet, HEAD_SECONDS + 1), "bytes nobody sent"
    waited = time.monotonic() - began
    assert HEAD_SECONDS - .2 < waited < HEAD_SECONDS + .5, f"idle for {waited:.2f} s"
    close([*busy, quiet])
    return f"served 0.7 s after its deadline, then closed after {waited:.2f} s"


def no_worker_needed(process, port):
    """Deadlines hold while every worker is busy."""
    quiet, silent = connect(port), connect(port)
    get(quiet)
    began = time.monotonic()
    time.sleep(HEAD_SECONDS - 1)
    busy = occupy(port)
    for peer in (silent, quiet):
        assert closed(peer, 3), "bytes nobody sent"
    waited = time.monotonic() - began
    assert waited < HEAD_SECONDS + .5, f"closed after {waited:.2f} s"
    release(busy)
    close([*busy, quiet, silent])
    return f"closed after {waited:.2f} s with every worker busy"


def timeout_calls(process, port):
    """A socket that has its timeouts is not given the same ones again (#367)."""
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder) / "calls"
        tracer = subprocess.Popen(["strace", "-f", "-e", "trace=setsockopt", "-o", log, "-p", str(process.pid)],
                                  stderr=subprocess.PIPE, text=True)
        try:
            line = tracer.stderr.readline()
            assert f"attached with {tasks(process)} threads" in line, line
            peer, counts = connect(port), []
            for _ in range(6):
                get(peer)
                # Long enough for the worker to leave.
                time.sleep(.3)
                counts.append(sum(log.read_text().count(name) for name in ("SO_RCVTIMEO", "SO_SNDTIMEO")))
            peer.close()
        finally:
            tracer.send_signal(signal.SIGINT)
            tracer.communicate(timeout=10)
    # Rattle needs both for the first request. Blood polls instead.
    assert counts[0] == {EXAMPLES["blood"][1]: 0, EXAMPLES["rattle"][1]: 2}[port], f"first request: {counts[0]} calls"
    assert counts[-1] == counts[0], f"{counts[-1] - counts[0]} more timeout calls for 5 more requests"
    return f"{counts[-1]} timeout calls for {len(counts)} requests"


def full_and_waiting(process, port):
    """A full listener does not close a client whose request waits."""
    busy = occupy(port, WORKERS - 1)
    quiet, last = connect(port), connect(port)
    get(quiet)
    get(last)
    # One more than the limit. The free worker holds it, and the keeper soon
    # looks for the longest silent connection. By then that one has a request
    # waiting, because the last worker is busy too.
    extra = connect(port)
    extra.sendall(GET)
    time.sleep(.02)
    last.sendall(UPLOAD[:-3])
    time.sleep(.02)
    quiet.sendall(GET)
    time.sleep(1.5)
    release([*busy, last])
    answered(quiet)
    answered(extra)
    close([*busy, last, quiet, extra])
    return "kept the client whose request was waiting"


def check(name, only=None):
    port = EXAMPLES[name][1]
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(hard, max(soft, 4096)), hard))
    for limits, checks in (([], (many, last_worker, same_batch, paused, next_request, quota, timeout_calls, no_worker_needed, late_worker)), ([str(WORKERS + 1)], (full_and_waiting,))):
        checks = [one for one in checks if only in (None, one)]
        if not checks:
            continue
        with server(COMMANDS[name](str(port), *limits), port) as process:
            for one in checks:
                print(f"{name} {one.__name__}: {one(process, port)}", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run without -O")
    for name in sys.argv[1:] or COMMANDS:
        check(name)
