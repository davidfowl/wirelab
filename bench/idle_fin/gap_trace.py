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
from tests.library.head_timeline import PROBE, connection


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


class Inconclusive(Exception):
    """The trace or client schedule cannot establish the requested comparison."""


def requests(events, count):
    # No pipelining. Separate waits at successful reads in worker order.
    # Monotonic client times and strace wall times have different origins.
    if not events or events[0].name != "accepted" or events[-1].name != "FIN":
        raise Inconclusive("missing connection boundaries")
    start = 1
    paths = []
    for index, event in enumerate(events[1:-1], 1):
        if event.name not in {"poll", "ready", "armed", "EAGAIN", "read"}:
            raise Inconclusive(f"unexpected event {event}")
        if event.name == "read":
            path = events[start:index + 1]
            names = [e.name for e in path]
            if names.count("poll") != names.count("ready"):
                raise Inconclusive("unpaired readiness event")
            if event.value != len(LAST if len(paths) == count - 1 else GET):
                raise Inconclusive(f"expected one full request per read, got {event.value} bytes")
            paths.append(path)
            start = index + 1
    if start != len(events) - 1 or len(paths) != count:
        raise Inconclusive("worker trace did not cover the complete exchange")
    return paths


def check_short(paths, rows):
    # Include the initial request in the shape check, but only reuse can
    # demonstrate a short or long gap. Either path may win near the timer.
    prompt = ("armed", "read")
    fallback = ("armed", "EAGAIN", "poll", "ready", "armed", "read")
    witnessed = set()
    for index, path in enumerate(paths):
        names = tuple(e.name for e in path)
        if names not in (prompt, fallback):
            if names in (prompt[1:], fallback[1:]):
                raise Inconclusive(f"request {index} missing initial timer")
            raise AssertionError(f"request {index} unexpected short wait {names}")
        if path[0].value != PROBE * 1000:
            raise AssertionError(f"request {index} armed for {path[0].value} us")
        if index:
            row = rows[index - 1]
            if names == prompt and row["target_ms"] == 0 and row["gap_ms"] < PROBE:
                witnessed.add("prompt")
            if names == fallback and row["target_ms"] == GAPS_MS[-1] and row["gap_ms"] >= PROBE:
                witnessed.add("fallback")
    missing = {"prompt", "fallback"} - witnessed
    if missing:
        raise Inconclusive(f"missing reuse witness for {sorted(missing)}")


def measure(binary, cycles, check=False):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        complete = False
        try:
            with trace(binary, root, clients=1) as (address, digest):
                port, rows = exercise(address, cycles)
                complete = True
        except TimeoutError as error:
            # Once the client verified EOF, the only remaining wait is
            # for strace to flush the shutdown records.
            if complete:
                raise Inconclusive(str(error)) from error
            raise
        try:
            events = list(connection(root, port))
        except AssertionError as error:
            raise Inconclusive(f"cannot decode worker trace: {error}") from error
    paths = requests(events, len(rows) + 1)
    for path, row in zip(paths[1:], rows, strict=True):
        calls = Counter(event.name for event in path)
        row.update(receive_timers=calls["armed"], eagain=calls["EAGAIN"],
                   polls=calls["poll"], reads=calls["read"] + calls["EAGAIN"])
    report = dict(sha256=digest, gaps=rows)
    if check:
        report["paths"] = [[(event.name, event.value) for event in path] for path in paths]
        try:
            check_short(paths, rows)
            report["status"] = "passed"
        except (Inconclusive, AssertionError) as error:
            report["status"] = "inconclusive" if isinstance(error, Inconclusive) else "failed"
            report["error"] = str(error)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("hello", type=Path, nargs="+")
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--check-short", action="store_true",
                        help="require both wait paths of the short receive build")
    args = parser.parse_args()
    if not __debug__ or args.cycles < 1 or 1 + len(GAPS_MS) * args.cycles > 100:
        parser.error("enable assertions and choose positive cycles within the 100 request limit")
    failed = False
    for path in args.hello:
        try:
            result = measure(path, args.cycles, args.check_short)
        except Inconclusive as error:
            result = dict(status="inconclusive", error=str(error))
        except (OSError, RuntimeError, AssertionError, ValueError) as error:
            result = dict(status="failed", error=repr(error))
        print(json.dumps(result), flush=True)
        failed |= "error" in result
    raise SystemExit(int(failed))
