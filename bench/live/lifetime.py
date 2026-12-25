"""Check event-stream budgets against one stalled and one reading client on Linux."""
import argparse
from contextlib import contextmanager
import json
import socket
import sys
from time import monotonic, sleep

from bench.library import process_clock
from bench.live.__main__ import HOSTS, launch, port, sample
from bench.live.deadline import TIMEOUT
from bench.live.stream import COMMENT, Events
from bench.pressure import queued
from comparison.boundary.run import receive
from tests.library.consumers import request

GRACE_MS = 1000
STOP_SLACK = 1.0  # Same scheduling allowance as conformance/shutdown.py, in seconds.
PERIOD_MS = 100
COUNT = 316
LONG_MS = 45000
SHORT_MS = 3000
UPDATE = request(b"POST", b"/message", b"Content-Length: 1\r\n") + b"x"


def post(peer):
    with peer.makefile("rb") as reader:
        peer.sendall(UPDATE)
        receive(reader, 204, b"")


def stop(server, expected):
    start = monotonic()
    server.stdin.write(b"stop\n")
    server.stdin.flush()
    assert server.wait(timeout=TIMEOUT) == 0
    elapsed = monotonic() - start
    status = server.stdout.read().decode().strip()
    assert status == "stopped " + expected, (status, expected)
    assert elapsed <= GRACE_MS / 1000 + STOP_SLACK, elapsed
    if expected == "TimedOut":
        assert elapsed >= GRACE_MS / 1000 - 0.05, elapsed
    return round(elapsed * 1000, 2)


@contextmanager
def stalled(address):
    # Advertise a small window from the handshake. Read exactly one event,
    # then leave the socket open without consuming any more output.
    with socket.socket() as peer:
        peer.settimeout(TIMEOUT)
        peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        peer.connect(address)
        start = monotonic()
        peer.sendall(request(b"GET", b"/events/padded"))
        with peer.makefile("rb") as reader:
            stream = Events(reader, padded=True)
            stream.event()
            yield peer, start
            # Cancellation must leave an interrupted prefix, never a last chunk.
            stream.interrupted()


def expiry(name):
    """The waiting POST needs the only slot. Nobody drains the blocked response."""
    address = ("127.0.0.1", port())
    command = HOSTS[name] + list(map(str, [address[1], 1, 5, 500, GRACE_MS, SHORT_MS]))
    with launch(command, TIMEOUT) as server:
        with stalled(address) as (slow, start):
            # Wait until a substantial backlog is visible at the server.
            while queued(slow) < len(COMMENT) * 2:
                if monotonic() - start > SHORT_MS / 2000:
                    raise TimeoutError("no TCP backlog before half the write budget")
                sleep(0.01)
            backlog = queued(slow)
            with socket.create_connection(address, TIMEOUT) as waiter:
                post(waiter)
                elapsed = (monotonic() - start) * 1000
                assert SHORT_MS - 1 <= elapsed <= SHORT_MS + STOP_SLACK * 1000, elapsed
        return dict(host=name, mode="expiry", queued_bytes=backlog, next_ms=round(elapsed, 2),
                    stop_ms=stop(server, "Drained"))


def finite(name, quick):
    """One finite stream finishes and reuses its connection while a second stalls."""
    address = ("127.0.0.1", port())
    period, write = (5, 8000) if quick else (PERIOD_MS, LONG_MS)
    command = HOSTS[name] + list(map(str, [address[1], 2, period, 500, GRACE_MS, write, COUNT]))
    with launch(command, TIMEOUT) as server:
        cpu = process_clock(server.pid)
        start_cpu = cpu()
        result = dict(host=name, mode="quick" if quick else "long", period_ms=period,
                      write_ms=write, events=COUNT, before=sample(server.pid))
        with stalled(address) as (slow, _):
            with socket.create_connection(address, TIMEOUT) as fast, fast.makefile("rb") as reader:
                sent = monotonic()
                fast.sendall(request(b"GET", b"/events"))
                stream = Events(reader)
                stream.event()
                first = monotonic()
                for number in range(1, COUNT):
                    stream.event()
                    if number == COUNT // 2:
                        result["middle"] = sample(server.pid)
                        result["middle_queue"] = queued(slow)
                elapsed = monotonic() - first
                result["span_ms"] = round(1000 * elapsed, 2)
                if not quick:
                    assert elapsed > 30, result
                # A terminal chunk is required before we ask for another reply.
                stream.finish()
                result["terminal_ms"] = round((monotonic() - sent) * 1000, 2)
                assert result["terminal_ms"] < write, result
                fast.sendall(UPDATE)
                receive(reader, 204, b"")
            with socket.create_connection(address, TIMEOUT) as fresh:
                post(fresh)
            result["end_queue"] = queued(slow)
            assert min(result["middle_queue"], result["end_queue"]) > len(COMMENT)
            result["end"] = sample(server.pid)
            result["cpu_ms"] = round((cpu() - start_cpu) / 1e6, 2)
            result["stop_ms"] = stop(server, "TimedOut")
        return result


def cooperative(name, quick):
    """With no event limit, wake a reading producer during a scheduled wait."""
    address = ("127.0.0.1", port())
    period, write = (5, 8000) if quick else (PERIOD_MS, LONG_MS)
    command = HOSTS[name] + list(map(str, [address[1], 1, period, 500, GRACE_MS, write]))
    with launch(command, TIMEOUT) as server:
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            sent = monotonic()
            peer.sendall(request(b"GET", b"/events"))
            stream = Events(reader)
            stream.event()
            first = monotonic()
            for _ in range(1, COUNT):
                stream.event()
            span = monotonic() - first
            if not quick:
                assert span > 30, span
            # Keep the connection open until the server has attempted the last
            # chunk. It must be present even if the listener reports Drained.
            stop_ms = stop(server, "Drained")
            events = stream.drain()
            elapsed = (monotonic() - sent) * 1000
            assert elapsed < write, elapsed
            return dict(host=name, mode="cooperative", period_ms=period, write_ms=write,
                        events=events, span_ms=round(span * 1000, 2), stop_ms=stop_ms,
                        eof_ms=round(elapsed, 2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hosts", nargs="+", choices=HOSTS)
    parser.add_argument("--quick", action="store_true", help="exercise the schedule without qualifying 30 seconds")
    args = parser.parse_args()
    if not __debug__ or sys.platform != "linux":
        parser.error("run on Linux with assertions enabled")
    for name in args.hosts:
        print(json.dumps(expiry(name)), flush=True)
        print(json.dumps(finite(name, args.quick)), flush=True)
        print(json.dumps(cooperative(name, args.quick)), flush=True)


if __name__ == "__main__":
    main()
