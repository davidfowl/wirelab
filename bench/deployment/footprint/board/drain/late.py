"""GET and half-close under matched late input. No isolated close-cost claim."""
import argparse
from collections import Counter
import errno
from concurrent.futures import ThreadPoolExecutor
from itertools import repeat
import json
import os
from pathlib import Path
import socket
from statistics import median
from threading import Barrier
import time

from comparison.boundary.run import read_head
from ...conserve.report import read, ratio
from ...first_fill.paced.retained.run import drained
from .capture import application, artifacts, base, board, require, schedule, shared, validate as check_builds

HERE = Path(__file__).parent
SIZES = (0, 256, 8193, 65536)
COUNT, WORKERS = 200, 8
PAYLOAD = bytes(range(256)) * 4


def sizes(batch):
    # All arms in a batch see the same order. Mirror consecutive batches.
    i = (batch - 1) // 2
    order = SIZES[i:] + SIZES[:i]
    return order if batch % 2 else order[::-1]


def exchange(late):
    with socket.create_connection(("127.0.0.1", base.PORT), timeout=10) as peer, peer.makefile("rb") as reader:
        peer.sendall(b"GET /tasks/1 HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n")
        fields = read_head(reader, 200)
        require(fields.get_all("Connection") == ["close"] and "Transfer-Encoding" not in fields
                and fields.get_all("Content-Length") == ["1024"] and fields.get_all("ETag") == ['"1"']
                and fields.get_all("Content-Type") == ["text/plain"], "unexpected reply")
        require(reader.read(len(PAYLOAD)) == PAYLOAD and reader.read(1) == b"", "body or FIN")
        # RFC 9112 §9.6. Local send success cannot count remote bytes discarded.
        stage = "send"
        try:
            peer.sendall(late)
            stage = "shutdown"
            peer.shutdown(socket.SHUT_WR)
        except OSError as error:
            if error.errno not in (errno.EPIPE, errno.ECONNRESET, errno.ENOTCONN):
                raise
            return stage + "_" + errno.errorcode[error.errno]
        return "complete"


def measure(root, batch, arm, pins):
    binary = pins["small/Store" if arm == "small" else "stock/Store"]
    groups = []
    with application(root, arm) as (proc, ids):
        require(set(ids) == {proc.pid} and os.sched_getaffinity(proc.pid) == {0, 1}
                and base.digest(Path(f"/proc/{proc.pid}/exe")) == binary, "server identity")
        board.seed(base.PORT, PAYLOAD)
        drained(ids)
        clock = base.process_clock(proc.pid)
        # Pin this driver before creating its threads. Restore for the next launch.
        os.sched_setaffinity(0, {4})
        try:
            with ThreadPoolExecutor(WORKERS) as pool:
                ready = Barrier(WORKERS, timeout=10)

                def prepare(_):
                    ready.wait()
                    return os.sched_getaffinity(0)

                require(all(mask == {4} for mask in pool.map(prepare, range(WORKERS))), "driver CPU")
                for size in sizes(batch):
                    late = b"x" * size
                    periods = shared.pace.throttling()["nr_throttled"]
                    before = clock()
                    start = time.monotonic_ns()
                    outcomes = Counter(pool.map(exchange, repeat(late, COUNT)))
                    wall = time.monotonic_ns() - start
                    empty = drained(ids)
                    groups.append(dict(size=size, checked=sum(outcomes.values()), outcomes=outcomes, drained=empty,
                                       wall_ns=wall, cpu_ns=clock() - before,
                                       throttled=shared.pace.throttling()["nr_throttled"] - periods))
        finally:
            os.sched_setaffinity(0, {0, 1})
        require(proc.poll() is None and base.identity(proc.pid) == ids, "server changed")
    return dict(batch=batch, arm=arm, binary=binary, workers=WORKERS, groups=groups,
                server_cpus=[0, 1], driver_cpus=[4])


def capture(root):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "2", "expected two server CPUs and assertions")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD",
                                         "DOTNET_EVENTPIPE")) for k in os.environ), "runtime overrides")
    pins = artifacts(root)
    with (root / "late.jsonl").open("x") as log:
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm in schedule():
            print(batch, arm, flush=True)
            shared.quota()
            row = measure(root, batch, arm, pins)
            shared.quota()
            print(json.dumps(row), file=log, flush=True)
    require(artifacts(root) == pins, "builds changed")


def validate(pins, rows):
    check_builds(pins)
    data = {}
    for row, (batch, arm) in zip(rows, schedule(), strict=True):
        require(row["server_cpus"] == [0, 1] and row["driver_cpus"] == [4], "affinity")
        require((row["batch"], row["arm"], row["workers"]) == (batch, arm, WORKERS), "wrong run")
        require(row["binary"] == pins["small/Store" if arm == "small" else "stock/Store"], "wrong binary")
        for g, size in zip(row["groups"], sizes(batch), strict=True):
            outcomes = g["outcomes"]
            allowed = {"complete"} | {stage + "_" + name for stage in ("shutdown", "send")
                                     for name in ("EPIPE", "ECONNRESET", "ENOTCONN")}
            require(outcomes.keys() <= allowed and sum(outcomes.values()) == COUNT and
                    all(type(v) is int and v > 0 for v in outcomes.values()), "incomplete outcomes")
            require(all(type(v) is int for k, v in g.items() if k != "outcomes") and
                    (g["size"], g["checked"], g["drained"]) == (size, COUNT, 0)
                    and g["throttled"] >= 0 and min(g["cpu_ns"], g["wall_ns"]) > 0, "incomplete window")
            data[batch, arm, size] = g
    require(len(data) == 72, "missing launch or size")
    return data


def report(root, filename="late.jsonl"):
    pins, rows = read(root / filename)
    require(pins == (read(HERE / "trials.jsonl")[0] if root == HERE else artifacts(root)), "different builds")
    data = validate(pins, rows)
    summarize(data)


def summarize(data):
    print(sum(g["throttled"] for g in data.values()), "throttled periods")
    print(len(data) * COUNT, "validated GETs and server FINs")
    for key, g in data.items():
        if g["outcomes"] != {"complete": COUNT}:
            print("FAILED client close", key, g["outcomes"])
    print("Late bytes, metric, median us/connection stock small repeat, median paired change %,",
          "largest control spread %, below both / above both in six batches")
    for size in SIZES:
        if any(g["outcomes"] != {"complete": COUNT} for g in data.values() if g["size"] == size):
            print(size, "incomplete client closes, no timing comparison")
            continue
        for key in ("cpu_ns", "wall_ns"):
            triples = [[data[b, a, size][key] for a in ("stock", "small", "repeat")] for b in range(1, 7)]
            values = [median(v) / COUNT / 1000 for v in zip(*triples, strict=True)]
            delta = 100 * (median(map(ratio, triples)) - 1)
            spread = max(200 * abs(a - b) / (a + b) for a, _, b in triples)
            print(size, key, *(round(float(v), 3) for v in (*values, delta, spread)),
                  sum(c < min(a, b) for a, c, b in triples), sum(c > max(a, b) for a, c, b in triples))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    parser.add_argument("--confirm", action="store_true", help="replay the archived repeat")
    parser.add_argument("root", nargs="?", type=Path)
    args = parser.parse_args()
    if args.capture and not args.root:
        parser.error("specify a build directory for capture")
    if args.confirm and (args.capture or args.root):
        parser.error("--confirm reads the archived repeat only")
    if args.capture:
        capture(args.root.resolve())
    else:
        report((args.root or HERE).resolve(), "confirm.jsonl" if args.confirm else "late.jsonl")
