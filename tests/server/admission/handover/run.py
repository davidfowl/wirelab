"""Count requests that a full listener drops without telling the client.

More clients than slots. Every client honours Connection: close, looks for EOF
before it sends, and never sends early. A request is lost if its connection
ends before the first byte of a reply that nobody announced as the last.
"""
import argparse
import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
import random
import socket
import subprocess
import time

from tests.library.idle_slots import FULL

GET = b"GET / HTTP/1.1\r\nHost: local\r\n\r\n"


@contextmanager
def listener(program, *, output=subprocess.DEVNULL, arguments=()):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    limits = next((full for name, full in FULL.items() if name in program), [])
    host = ["dotnet"] if program.endswith(".dll") else []
    process = subprocess.Popen([*host, program, str(port), *limits, *arguments], stdout=output)
    try:
        for _ in range(200):
            try:
                socket.create_connection(("127.0.0.1", port), 1).close()
                break
            except OSError:
                time.sleep(.05)
        time.sleep(.3)
        yield process, port
    finally:
        process.kill()
        process.wait()


def cpu(pid):
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return (int(fields[11]) + int(fields[12])) / 100


async def client(port, rng, until, slow, tally, batch, trace=None, limit=None):
    """One closed loop. Pause 30 ms, or 100 to 400 ms with probability slow.
    Each turn sends batch GETs in one write. Only the last reply may close."""
    done = 0
    connected = False
    reader = writer = None
    try:
        while time.monotonic() < until:
            if writer is None or reader.at_eof():
                if writer is not None:
                    if trace is not None:
                        events.append(("noticed", time.monotonic_ns()))
                    tally["noticed"] += 1
                    writer.close()
                begin = time.monotonic()
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                if trace is not None:
                    events = [("connect", round(begin * 1e9))]
                    trace.append((writer.get_extra_info("sockname")[1], events))
                if limit is not None:
                    if connected:
                        tally["reconnects"] += 1
                    connected = True
                fresh = True
            sent = time.monotonic()
            try:
                if trace is not None:
                    events.append(("send", time.monotonic_ns()))
                writer.write(GET * batch)
                if trace is not None:
                    events.append(("queued", time.monotonic_ns()))
                for _ in range(batch - 1):
                    head = await reader.readuntil(b"\r\n\r\nHello World!")
                    if b"\r\nconnection: close\r\n" in head.lower():
                        tally["cut"] += 1
                head = await reader.readuntil(b"\r\n\r\n")
            except (asyncio.IncompleteReadError, ConnectionError) as error:
                if getattr(error, "partial", b""):
                    raise AssertionError(f"truncated head {error.partial!r}") from error
                tally["lost_new" if fresh else "lost"] += 1
                if trace is not None:
                    events.append(("lost", time.monotonic_ns()))
                writer.close()
                writer = None
                continue
            head = head.lower()
            assert head.startswith(b"http/1.1 200 "), head
            length = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
            assert await reader.readexactly(length) == b"Hello World!"
            now = time.monotonic()
            if trace is not None:
                events.append(("announced" if b"\r\nconnection: close\r\n" in head else "reply",
                               round(now * 1e9)))
            (tally["admission"] if fresh else tally["reply"]).append((now - (begin if fresh else sent)) * 1000)
            fresh = False
            done += 1
            if b"\r\nconnection: close\r\n" in head:
                tally["announced"] += 1
                tally["served"].append((now - begin) * 1000)
                writer.close()
                writer = None
            if done == limit:
                if writer is None:
                    tally["last_announced"] += 1
                break
            if slow is not None:
                delay = rng.uniform(.1, .4) if rng.random() < slow else .03
                if trace is not None and writer is not None:
                    events.append(("sleep", time.monotonic_ns(), round(delay * 1e9)))
                await asyncio.sleep(delay)
                if trace is not None and writer is not None:
                    events.append(("wake", time.monotonic_ns()))
    finally:
        tally["done"].append(done)
        if writer is not None:
            writer.close()


def percentile(values, q):
    values = sorted(values)
    return round(values[min(len(values) - 1, int(len(values) * q))], 2) if values else None


async def drive(port, clients, seconds, slow, seed, batch, trace=None, limit=None):
    tally = dict(lost=0, lost_new=0, noticed=0, announced=0, cut=0, served=[], admission=[], reply=[], done=[])
    if limit is not None:
        tally.update(reconnects=0, last_announced=0)
    until = time.monotonic() + seconds
    # A connection that waits past the end of the run is not a loss.
    jobs = [asyncio.create_task(client(port, random.Random(seed * 1000 + i), until, slow, tally, batch, trace, limit))
            for i in range(clients)]
    finished, waiting = await asyncio.wait(jobs, timeout=seconds + 1)
    for job in waiting:
        job.cancel()
    await asyncio.gather(*waiting, return_exceptions=True)
    for job in finished:
        job.result()
    return tally


def trial(program, clients, seconds, slow, seed, batch=1, *, trace=None, output=subprocess.DEVNULL):
    with listener(program, output=output) as (process, port):
        before, start = cpu(process.pid), time.monotonic()
        tally = asyncio.run(drive(port, clients, seconds, slow, seed, batch, trace))
        used, elapsed = cpu(process.pid) - before, time.monotonic() - start
    replies = sum(tally["done"])
    return dict(clients=clients, slow=slow, seed=seed, replies=replies, per_second=round(replies / elapsed),
                cpu_us=round(used * 1e6 / max(1, replies), 1), lost=tally["lost"], lost_new=tally["lost_new"],
                noticed=tally["noticed"], announced=tally["announced"], cut=tally["cut"],
                shortest_ms=min(tally["served"], default=None),
                least=min(tally["done"]), most=max(tally["done"]),
                admission_ms=[percentile(tally["admission"], q) for q in (.5, .99, 1)],
                reply_ms=[percentile(tally["reply"], q) for q in (.5, .99, 1)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", nargs="+", help="name=path of each .dll or native binary to compare")
    parser.add_argument("--clients", type=int, default=160)
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--pairs", type=int, default=3)
    parser.add_argument("--slow", type=float, default=.05, help="share of pauses from 100 to 400 ms")
    parser.add_argument("--no-pause", action="store_true", help="send the next request at once")
    args = parser.parse_args()
    servers = [item.split("=", 1) for item in args.server]
    for pair in range(args.pairs):
        for name, program in servers if pair % 2 == 0 else reversed(servers):
            row = trial(program, args.clients, args.seconds, None if args.no_pause else args.slow, pair + 1)
            print(json.dumps(dict(build=name, pair=pair + 1, **row)), flush=True)


if __name__ == "__main__":
    main()
