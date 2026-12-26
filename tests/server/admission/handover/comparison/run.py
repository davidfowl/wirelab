"""Compare admission policies with ordinary closed-loop GETs on local TCP listeners."""
import argparse
import asyncio
from collections import Counter
from contextlib import contextmanager
import json
from pathlib import Path
import random
import socket
import subprocess
import sys
import tempfile
import time

from bench.library import memory, process_clock
from ..run import GET, percentile
from . import nginx

SERVERS = ("csharp", "blood", "rattle", "nginx", "go", "kestrel")
CASES = ((8, 9), (8, 16), (0, 129), (0, 256))
DELAY = .010
PAUSE = .030
BODY = b"Hello World!"


def command(root, name, port, limit, work):
    if name == "nginx":
        return nginx.command(root / "nginx-build/objs/nginx", work, port, limit)
    if name == "rattle":
        return [root / name, str(port)] + (["0", str(limit)] if limit else [])
    if name == "blood":
        return [root / name, str(port)]  # eight workers in both profiles
    args = [str(port), str(limit)]
    if name == "go":
        return [root / "go-hello", *args]
    dll = {"csharp": "Hello.dll", "kestrel": "Kestrel.dll"}[name]
    return ["dotnet", root / name / dll, *args]


@contextmanager
def listener(root, name, limit, *, output=subprocess.DEVNULL):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory() as tmp:
        cmd = command(root, name, port, limit, Path(tmp))
        with subprocess.Popen(cmd, stdout=output, stderr=subprocess.DEVNULL) as proc:
            try:
                for _ in range(200):
                    if proc.poll() is not None:
                        raise RuntimeError(f"{name} exited before startup")
                    try:
                        with socket.create_connection(("127.0.0.1", port), 1) as peer:
                            peer.sendall(GET)
                            with peer.makefile("rb") as stream:
                                if not stream.readline().startswith(b"HTTP/1.1 200 "):
                                    raise ValueError("readiness GET failed")
                        break
                    except ConnectionRefusedError:
                        time.sleep(.05)
                else:
                    raise TimeoutError("startup")
                time.sleep(.3)
                yield proc.pid, port
                if proc.poll() is not None:
                    raise RuntimeError(f"{name} exited during trial")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


async def receive(reader):
    """Return a distinct outcome for silence, a partial reply, or a complete GET."""
    started = False
    try:
        first = await reader.readexactly(1)
        started = True
        head = first + await reader.readuntil(b"\r\n\r\n")
        status, *lines = head[:-4].split(b"\r\n")
        fields = [(k.lower(), v.strip().lower()) for k, v in
                  (line.split(b":", 1) for line in lines)]
        if (not status.startswith(b"HTTP/1.1 200 ") or
                [v for k, v in fields if k == b"content-length"] != [b"12"] or
                any(k == b"transfer-encoding" for k, v in fields)):
            raise ValueError("unexpected status or framing")
        if await reader.readexactly(len(BODY)) != BODY:
            raise ValueError("wrong payload")
        closing = any(token.strip() == b"close" for name, value in fields
                      if name == b"connection" for token in value.split(b","))
        return "announced" if closing else "reply"
    except (asyncio.IncompleteReadError, ConnectionError):
        return "partial" if started else "empty"


async def client(port, rng, start, stop, counts, times, held, *, trace=None, delay=DELAY):
    loop = asyncio.get_running_loop()
    reader = writer = None
    done = 0
    first_ms = None
    phase = None
    try:
        async with asyncio.timeout(None) as budget:
            while loop.time() < stop:
                budget.reschedule(stop + 1)
                if writer and (reader.at_eof() or reader.exception()):
                    counts["noticed"] += 1
                    writer.close()
                    writer = None
                begin = loop.time()
                fresh = writer is None
                phase = "fresh" if fresh else "reuse"
                counts[phase] += 1
                if trace is not None:
                    attempt = dict(phase=phase, begin=time.monotonic_ns())
                    trace.append(attempt)
                if fresh:
                    try:
                        reader, writer = await asyncio.open_connection("127.0.0.1", port)
                    except (ConnectionRefusedError, ConnectionResetError):
                        if trace is not None:
                            attempt.update(result="refused", end=time.monotonic_ns())
                        counts["refused"] += 1
                        phase = None
                        await asyncio.sleep(2 * delay)
                        continue

                # The client has committed to this GET. Do not reconsider the
                # socket if it closes during simulated outbound travel.
                due = loop.time() + delay
                if trace is not None:
                    if fresh:
                        attempt["port"] = writer.get_extra_info("sockname")[1]
                    attempt["due"] = round(due * 1e9)
                if delay:
                    await asyncio.sleep(delay)
                times["dispatch"].append((loop.time() - due) * 1000)
                sent = loop.time()
                try:
                    if trace is not None:
                        attempt["write"] = time.monotonic_ns()
                    writer.write(GET)
                    if trace is not None:
                        attempt["queued"] = time.monotonic_ns()
                    await writer.drain()
                    if trace is not None:
                        attempt["drained"] = time.monotonic_ns()
                    outcome = await receive(reader)
                except ConnectionError:
                    outcome = "empty"
                received = loop.time()
                if trace is not None:
                    attempt["observed"] = time.monotonic_ns()
                # The cutoff bounds the wait for an outcome. Finish simulated
                # return travel once the server's outcome is already known.
                budget.reschedule(None)
                if delay:
                    await asyncio.sleep(delay)
                now = loop.time()
                if trace is not None:
                    # #309. Share the first_ms clock sample. A second read can
                    # be delayed by scheduling after a complete GET.
                    attempt.update(result=outcome, end=round(now * 1e9))
                counts[phase + "_" + outcome] += 1
                if outcome != "reply":
                    writer.close()
                    writer = None
                if outcome in ("reply", "announced"):
                    times[phase].append((now - begin) * 1000)
                    times["wire"].append((received - sent) * 1000)
                    done += 1
                    if first_ms is None:
                        first_ms = round((now - start) * 1000, 2)
                    phase = None
                    pause = rng.uniform(.1, .4) if rng.random() < .05 else PAUSE
                    await asyncio.sleep(min(pause, max(0, stop - loop.time())))
                else:
                    phase = None
    except TimeoutError:
        if not budget.expired():
            raise
        if phase:
            if trace is not None:
                attempt.update(result="pending", end=time.monotonic_ns())
            counts[phase + "_pending"] += 1
    finally:
        # Finishing clients must not free slots for waiters during the
        # observation grace period. Keep their connections until all finish.
        if writer:
            held.append(writer)
    return done, first_ms


async def drive(pid, port, clients, seconds, seed, *, trace=None, delay=DELAY):
    counts = Counter()
    times = {k: [] for k in ("fresh", "reuse", "dispatch", "wire")}
    held = []
    clock = process_clock(pid)
    before = clock()
    start = asyncio.get_running_loop().time()
    if trace is not None:
        trace.update(start=round(start * 1e9), attempts=[[] for _ in range(clients)])
    async with asyncio.TaskGroup() as group:
        jobs = [group.create_task(client(port, random.Random(seed*1000+i), start,
                                         start+seconds, counts, times, held,
                                         trace=trace["attempts"][i] if trace is not None else None,
                                         delay=delay))
                for i in range(clients)]
        await asyncio.sleep(seconds / 2)
        rss = memory(pid, "smaps_rollup", "Rss")
        pss = memory(pid, "smaps_rollup", "Pss")
    elapsed = asyncio.get_running_loop().time() - start
    cpu = clock() - before
    for writer in held:
        writer.close()
    completed, first = zip(*(job.result() for job in jobs))
    return dict(elapsed_ms=round(elapsed*1000, 2), cpu_ns=cpu, rss_kib=rss, pss_kib=pss,
                counts=dict(counts), completed=completed, first_ms=first,
                latency_ms={k: [percentile(v, p) for p in (.5, .99, 1)] for k, v in times.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--servers", choices=SERVERS, nargs="+", default=SERVERS)
    parser.add_argument("--matched-only", action="store_true")
    args = parser.parse_args()
    rng = random.Random(293)
    for number in range(1, args.rounds + 1):
        for limit, clients in CASES[:2] if args.matched_only else CASES:
            for name in rng.sample(args.servers, len(args.servers)):
                print(number, limit, clients, name, file=sys.stderr, flush=True)
                with listener(args.root.resolve(), name, limit) as (pid, port):
                    result = asyncio.run(drive(pid, port, clients, args.seconds, number))
                print(json.dumps(dict(server=name, round=number, limit=limit, clients=clients,
                                      seconds=args.seconds, **result)), flush=True)


if __name__ == "__main__":
    main()
