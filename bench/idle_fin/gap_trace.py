"""Count worker calls across keep-alive gaps. Run separately from latency tests."""
import argparse
from collections import Counter
import json
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import time

from bench.idle_fin.calls import trace
from bench.idle_fin.gaps import GAPS_MS
from bench.idle_fin.run import GET, LAST
from tests.library.consumers import HELLO, response
from tests.library.head_timeline import connection


def exercise(address, cycles):
    rows = []
    with socket.create_connection(address, 5) as peer, peer.makefile("rb") as reader:
        port = peer.getsockname()[1]
        peer.sendall(GET)
        response(reader, 200, HELLO)
        replied = time.monotonic_ns()
        for cycle in range(1, cycles + 1):
            for target in GAPS_MS:
                request = LAST if cycle == cycles and target == GAPS_MS[-1] else GET
                if target:
                    time.sleep(target / 1000)
                sent = time.monotonic_ns()
                peer.sendall(request)
                response(reader, 200, HELLO)
                gap, replied = sent - replied, time.monotonic_ns()
                rows.append(dict(cycle=cycle, target_ms=target, gap_ms=round(gap / 1e6, 4)))
        assert reader.read(1) == b""
    return port, rows


def requests(events):
    # No pipelining. Separate waits at successful reads in worker order.
    # Monotonic client times and strace wall times have different origins.
    assert events[0].name == "accepted" and events[-1].name == "FIN"
    calls = Counter()
    for event in events[1:-1]:
        assert event.name in {"poll", "ready", "armed", "EAGAIN", "read"}, event
        calls[event.name] += 1
        if event.name == "read":
            assert calls["poll"] == calls["ready"], calls
            yield event.value, calls
            calls = Counter()
    assert not calls, calls


def measure(binary, cycles):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        with trace(binary, root, clients=1) as (address, digest):
            port, rows = exercise(address, cycles)
        first, *reused = requests(list(connection(root, port)))
    assert first[0] == len(GET)
    for index, ((size, calls), row) in enumerate(zip(reused, rows, strict=True)):
        # Treat short reads as inconclusive for the one-read comparison.
        assert size == len(LAST if index == len(rows) - 1 else GET), (row, size)
        row.update(receive_timers=calls["armed"], eagain=calls["EAGAIN"],
                   polls=calls["poll"], reads=calls["read"] + calls["EAGAIN"])
    return dict(sha256=digest, gaps=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hello", type=Path, nargs="+")
    parser.add_argument("--cycles", type=int, default=3)
    args = parser.parse_args()
    if not __debug__ or args.cycles < 1 or 1 + len(GAPS_MS) * args.cycles > 100:
        parser.error("enable assertions and choose positive cycles within the 100 request limit")
    for path in args.hello:
        print(json.dumps(measure(path, args.cycles)), flush=True)
