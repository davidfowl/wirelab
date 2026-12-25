"""Observe the default write deadline with a continuously reading SSE client.

The observation starts after the response head. A stream ending before the
client leaves fails the experiment, including a correctly framed early end.
"""
import argparse
import json
import socket
import time

from bench.library import process_clock
from bench.live.__main__ import HOSTS, launch, port
from comparison.boundary.run import read_head, receive
from tests.library.consumers import request

POLL_MS = 500
GRACE_MS = 2000
TIMEOUT = 7


def observe(peer, reader, seconds, result):
    peer.sendall(request(b"GET", b"/events"))
    fields = read_head(reader, 200)
    assert fields.get("Transfer-Encoding") == "chunked"
    assert fields.get_content_type() == "text/event-stream"
    start = time.monotonic()
    stamps = result["event_ms"] = []
    pending = bytearray()
    try:
        while (left := seconds - (time.monotonic() - start)) > 0:
            peer.settimeout(left)
            size = reader.readline()
            if not size:
                return "eof_without_terminal"
            assert size.endswith(b"\r\n"), size
            length = int(size, 16)
            assert length >= 0
            if not length:
                assert reader.readline() == b"\r\n" and not pending
                return "terminal"
            data = reader.read(length)
            if len(data) < length or len(end := reader.read(2)) < 2:
                return "eof_mid_chunk"
            assert end == b"\r\n"
            # Event and chunk boundaries need not coincide.
            pending.extend(data)
            while b"\n\n" in pending:
                line, _, pending = pending.partition(b"\n\n")
                assert line == b"data: %d" % len(stamps), line
                stamps.append(round(1000 * (time.monotonic() - start), 2))
    except TimeoutError:
        pass
    except ConnectionResetError:
        return "reset"
    except (AssertionError, ValueError) as error:
        result["error"] = repr(error)
        return "invalid_stream"
    finally:
        result["observed_ms"] = round(1000 * (time.monotonic() - start), 2)
    # A silent socket could outlast the observation without making progress.
    # Demand at least one complete event in the second half of a long run.
    if not stamps or (seconds * 500 >= result["period_ms"] and stamps[-1] < seconds * 500):
        return "no_recent_event"
    return "observation_limit"


def run(host, seconds, event_ms):
    address = ("127.0.0.1", port())
    command = HOSTS[host] + list(map(str, [address[1], 8, event_ms, POLL_MS, GRACE_MS]))
    result = dict(host=host, period_ms=event_ms, limit_seconds=seconds)
    with launch(command, TIMEOUT) as server:
        cpu = process_clock(server.pid)
        before = cpu()
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            result["end"] = observe(peer, reader, seconds, result)
        result["cpu_ms"] = round((cpu() - before) / 1e6, 2)
        with socket.create_connection(address, TIMEOUT) as peer, peer.makefile("rb") as reader:
            start = time.monotonic()
            peer.sendall(request(b"GET", b"/poll?after=0"))
            receive(reader, 204, b"")
            result["poll_ms"] = round(1000 * (time.monotonic() - start), 2)
        start = time.monotonic()
        server.stdin.write(b"stop\n")
        server.stdin.flush()
        assert server.wait(timeout=TIMEOUT) == 0
        result["stop_ms"] = round(1000 * (time.monotonic() - start), 2)
        result["outcome"] = server.stdout.read().decode().strip()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hosts", nargs="+", choices=HOSTS)
    parser.add_argument("--seconds", type=int, default=33)
    parser.add_argument("--event-ms", type=int, default=100)
    args = parser.parse_args()
    if not __debug__ or args.seconds <= 0 or args.event_ms <= 0:
        parser.error("use positive times and run without -O")
    failed = False
    for host in args.hosts:
        result = run(host, args.seconds, args.event_ms)
        print(json.dumps(result), flush=True)
        failed |= (result["end"] != "observation_limit"
                   or result["poll_ms"] < POLL_MS - 1 or result["outcome"] != "stopped Drained")
    raise SystemExit(int(failed))


if __name__ == "__main__":
    main()
