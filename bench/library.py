"""Measure one Linux HTTP/1.1 server process at a time on validated loopback traffic."""
import argparse
from contextlib import contextmanager
import csv
import ctypes
from email.utils import formatdate
from functools import lru_cache
from math import ceil
import multiprocessing
from pathlib import Path
import socket
import sys
import tempfile
import time

from comparison.boundary.run import LINKS, LIBRARIES, PORTS, TIMEOUT, programs, receive
from comparison.boundary.sections import read_fields, values
from tests.interop import server
from tests.library.consumers import request

PER_CONNECTION = 64
VALID_LINKS = (LINKS, (b", ".join(LINKS),), (b",".join(LINKS),))


def process_clock(pid):
    # POSIX process clock includes user and kernel time on all server threads.
    clock_id = ctypes.c_int()
    code = ctypes.CDLL(None).clock_getcpuclockid(pid, ctypes.byref(clock_id))
    if code:
        raise OSError(code, "clock_getcpuclockid")
    return lambda: time.clock_gettime_ns(clock_id.value)


def memory(pid, file, field):
    for line in Path(f"/proc/{pid}/{file}").read_text().splitlines():
        if line.startswith(field + ":"):
            _, size, unit = line.split()
            assert unit == "kB"
            return int(size)
    raise RuntimeError(f"missing {field} for PID {pid}")


@lru_cache(maxsize=4)
def date(second):
    return formatdate(second, usegmt=True).encode("ascii")


def exchange(reader, engine, before, last, payload=None):
    assert reader.readline().startswith(b"HTTP/1.1 200 ")
    fields, _ = read_fields(reader)
    if payload is None:
        assert tuple(values(fields, b"link")) in VALID_LINKS
        assert values(fields, b"x-label") == [b"red:blue"]
        if engine in LIBRARIES:
            assert fields[b"link"] == [b" " + v for v in LINKS]
            assert fields[b"x-label"] == [b"   red:blue  "]
        payload = b"abc"
    assert values(fields, b"content-length") == [str(len(payload)).encode()]
    assert b"transfer-encoding" not in fields
    assert reader.read(len(payload)) == payload
    after = int(time.time())
    [stamp] = values(fields, b"date")
    assert before <= after and any(stamp == date(t) for t in range(before - 1, after + 1)), stamp
    close = any(v.lower() == b"close" for v in values(fields, b"connection"))
    assert close == last, fields.get(b"connection")
    if last:
        assert reader.read(1) == b""


def drive(engine, rounds, regular, closing, payload=None):
    samples = []
    for _ in range(rounds):
        start = time.perf_counter_ns()
        with socket.create_connection(("127.0.0.1", PORTS[engine]), TIMEOUT) as peer, peer.makefile("rb") as reader:
            for i in range(PER_CONNECTION):
                last = i == PER_CONNECTION - 1
                before = int(time.time())
                peer.sendall(closing if last else regular)
                exchange(reader, engine, before, last, payload)
                end = time.perf_counter_ns()
                samples.append(end - start)
                start = end
    return samples


def init_lane(barrier):
    global ready
    ready = barrier


def lane(*args):
    # A worker must not start a second batch before its peers begin the first.
    ready.wait(timeout=TIMEOUT)
    return drive(*args)


@contextmanager
def driver(lanes):
    if lanes == 1:
        yield drive
        return

    context = multiprocessing.get_context("spawn")
    with context.Pool(lanes, init_lane, (context.Barrier(lanes),)) as pool:
        def parallel(engine, rounds, regular, closing, payload):
            if rounds < lanes or rounds % lanes:
                raise ValueError("divide the connection count evenly between lanes")
            job = (engine, rounds // lanes, regular, closing, payload)
            batches = pool.starmap(lane, [job] * lanes, chunksize=1)
            return [sample for batch in batches for sample in batch]
        yield parallel


def measure(engine, cmd, warmup, rounds, *, fields=b"", body_size=None, snapshot=None, run=drive):
    target = b"/control/links" if body_size is None else b"/stored-body"
    payload = None if body_size is None else bytes(range(256)) * (body_size // 256) + bytes(range(body_size % 256))
    regular = request(b"GET", target, fields)
    closing = request(b"GET", target, fields + b"Connection: close\r\n")
    with server(cmd, PORTS[engine]) as proc:
        cpu = process_clock(proc.pid)
        def rss():
            return memory(proc.pid, "smaps_rollup", "Rss")

        idle = rss()
        if payload is not None:
            # Populate the store once, outside both measured intervals.
            with socket.create_connection(("127.0.0.1", PORTS[engine]), TIMEOUT) as peer, peer.makefile("rb") as reader:
                head = f"Content-Length: {len(payload)}\r\nConnection: close\r\n".encode()
                peer.sendall(request(b"PUT", target, head) + payload)
                receive(reader, 201, b"")
                assert reader.read(1) == b""
        run(engine, warmup, regular, closing, payload)
        warm = rss()
        if snapshot:
            snapshot(proc.pid)
        cpu_start = cpu()
        start = time.perf_counter_ns()
        times = run(engine, rounds, regular, closing, payload)
        wall_ns = time.perf_counter_ns() - start
        cpu_ns = cpu() - cpu_start
        if snapshot:
            snapshot(proc.pid)
        end = rss()
        high = memory(proc.pid, "status", "VmHWM")
        assert proc.poll() is None and cpu_ns > 0
    times.sort()
    n = len(times)
    assert n == rounds * PER_CONNECTION
    return dict(requests=n, wall_ns=wall_ns, cpu_ns=cpu_ns, cpu_us_per_request=round(cpu_ns/n/1000, 3),
                cpu_pct_one_core=round(100*cpu_ns/wall_ns, 2), idle_kib=idle, warm_kib=warm,
                end_kib=end, peak_kib=max(idle, warm, end, high), hwm_kib=high,
                rps=round(n*1e9/wall_ns), p50_us=times[ceil(.50*n)-1]/1000, p99_us=times[ceil(.99*n)-1]/1000)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--go-origin", type=Path)
    parser.add_argument("--nginx", type=Path)
    parser.add_argument("--before", type=Path, help="pair the native Rattle store with an earlier build")
    parser.add_argument("--body-size", type=int, help="PUT a binary object and measure GET responses of this size")
    parser.add_argument("--lanes", type=int, choices=(1, 4), default=1,
                        help="concurrent client processes sharing the connection counts")
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=128, help="measured connections per trial")
    parser.add_argument("--warmup", type=int, default=32, help="warmup connections per trial")
    args = parser.parse_args()
    if not __debug__ or min(args.trials, args.rounds, args.warmup) < 1:
        parser.error("use positive counts and run without -O")
    if args.warmup % args.lanes or args.rounds % args.lanes:
        parser.error("warmup and measured connections must divide evenly between lanes")
    if bool(args.go_origin) != bool(args.nginx) or (args.before and args.nginx):
        parser.error("supply --nginx with --go-origin, or --before alone")
    if args.body_size is not None and (args.nginx or not 1 <= args.body_size <= 16 * 1024 * 1024):
        parser.error("use --body-size with the three project libraries and a size from 1 to 16777216")
    writer = None
    with tempfile.TemporaryDirectory() as work, driver(args.lanes) as run:
        commands = programs(Path(work), args.go_origin, args.nginx)
        if args.before:
            commands = {"before": [str(args.before.resolve()), str(PORTS["Rattle"])], "Rattle": commands["Rattle"]}
        for name in ("before", "Rattle"):
            if name in commands:
                binary = Path(commands[name][0])
                if binary.read_bytes() != binary.with_suffix(".verdict").read_bytes():
                    raise ValueError(f"{binary} differs from its native verdict")
        order = list(commands)
        for i in range(args.trials):
            for label in order:
                engine = "Rattle" if label == "before" else label
                metrics = measure(engine, commands[label], args.warmup, args.rounds, body_size=args.body_size, run=run)
                row = dict(server=label, trial=i+1, lanes=args.lanes, warmup=args.warmup*PER_CONNECTION, **metrics)
                if args.body_size is not None:
                    row["body_bytes"] = args.body_size
                if writer is None:
                    writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
                    writer.writeheader()
                writer.writerow(row)
                sys.stdout.flush()
            order.append(order.pop(0))


if __name__ == "__main__":
    main()
