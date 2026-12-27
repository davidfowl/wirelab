"""Short paired Linux listener trials. Run with Python assertions enabled."""
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
from select import select
import socket
from subprocess import PIPE, Popen
import sys
from time import perf_counter_ns as now, process_time_ns, sleep

from bench.library import memory, process_clock
from comparison.boundary.run import TIMEOUT, receive
from tests.library.consumers import request
from ....check import require
from ....run import digest
from ..pressure import CONTROL, GET, PREFIX, SIZE, connect, pause, put, sample

CASES = ((8, CONTROL), (7, SIZE), (8, SIZE), (8, SIZE * 4))
WINDOW = 200_000_000
PROBE = request(b"GET", b"/control/links")


def schedule():
    for trial in range(1, 5):
        for count, size in CASES if trial % 2 else reversed(CASES):
            for requested in (0, 2 * SIZE) if trial % 2 else (2 * SIZE, 0):
                yield trial, count, size, requested


@contextmanager
def server(binary, requested):
    with socket.socket() as listener:
        if requested:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, requested)
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        listener.setblocking(False)
        address = listener.getsockname()
        effective = listener.getsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF)
        fd = listener.fileno()
        with Popen([binary, str(fd)], pass_fds=(fd,), stdin=PIPE, stdout=PIPE) as proc:
            listener.close()
            try:
                require(select([proc.stdout], [], [], TIMEOUT)[0] and
                        proc.stdout.readline() == b"ready\n", "startup")
                yield proc, address, effective
                out, _ = proc.communicate(b"stop\n", timeout=TIMEOUT)
                require(out == b"draining\ndrained\n" and proc.returncode == 0, "drain")
            finally:
                if proc.poll() is None:
                    proc.kill()


def trial_run(binary, trial, count, size, requested):
    expected = bytes(range(256)) * (size // 256)
    with server(binary, requested) as (proc, address, effective), ExitStack() as stack:
        writer = connect(stack, address=address)
        ack = stack.enter_context(writer.makefile("rb"))
        peers = [connect(stack, True, address=address) for _ in range(count)]
        settings = [[s.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF),
                     s.getsockopt(socket.IPPROTO_TCP, socket.TCP_MAXSEG)] for s in peers]
        put(writer, ack, expected, 201)
        writer.sendall(GET)
        receive(ack, 200, expected)
        clock = process_clock(proc.pid)
        warm = memory(proc.pid, "smaps_rollup", "Pss")
        cpu = clock()
        driver = process_time_ns()
        for peer in peers:
            pause(peer, expected)

        start = now()
        writer.sendall(PROBE)
        sent = now() - start
        complete = None
        if select([writer], [], [], max(0, WINDOW - sent) / 1e9)[0]:
            receive(ack, 200, b"abc")
            complete = now() - start
        sleep(max(0, WINDOW - (now() - start)) / 1e9)
        wake = now() - start

        queues = sample(peers, port=address[1])
        held = memory(proc.pid, "smaps_rollup", "Pss")
        drain = now() - start
        for peer in peers:
            with peer.makefile("rb") as reader:
                require(reader.read(size - PREFIX) == expected[PREFIX:], "body remainder")
                peer.sendall(PROBE)
                receive(reader, 200, b"abc")
        if complete is None:
            receive(ack, 200, b"abc")
        server_ns = clock() - cpu
        client_ns = process_time_ns() - driver
        return dict(trial=trial, count=count, size=size, requested=requested, effective=effective,
                    settings=settings, queues=queues, warm_kib=warm, held_kib=held,
                    server_ns=server_ns, client_ns=client_ns, sent_ns=sent,
                    complete_ns=complete, wake_ns=wake, drain_ns=drain)


def capture(binary):
    require(__debug__, "run without -O")
    print(json.dumps(dict(binary=digest(binary), cpu=sorted(os.sched_getaffinity(0)),
                          kernel=os.uname().release)), flush=True)
    for key in schedule():
        print(json.dumps(trial_run(binary, *key)), flush=True)


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve())
