"""Fill one shared nginx request limit, return one place and check a new GET."""
import argparse
import asyncio
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from bench.rollout.canary import trial
from bench.soak import run
from . import CONNECTIONS, WORKERS, admission, settings

TEMPLATE = Path(__file__).with_name("capacity.conf.in")
LIMIT = run.STEADY + run.SLOW + run.STALLED + run.RESETS + run.BURST


def check_log(text, origin):
    if not text.endswith("\n") or text.count("\n") != LIMIT + 2:
        raise ValueError("expected complete access log for all offers")
    workers, rows = [], []
    for line in text.splitlines():
        worker, _, fields = line.partition(" ")
        if not worker.isdecimal():
            raise ValueError("missing worker identity")
        workers.append(worker)
        rows.append(fields)
    split = Counter(worker for worker, fields in zip(workers, rows) if fields.startswith("POST "))
    if len(set(workers)) != 2 or len(split) != 2:
        raise ValueError("both workers must have outstanding uploads")
    passed = f"PASSED 127.0.0.1:{origin} 200 200"
    holders = [f"POST /sum?{i} {passed}" for i in range(LIMIT)]
    if rows[:3] != ["GET /echo?busy REJECTED - - 503", holders[0], f"GET /echo?fresh {passed}"]:
        raise ValueError("expected local refusal, first upload, then new GET")
    if sorted(rows[3:]) != sorted(holders[1:]):
        raise ValueError("each remaining upload must reach the selected origin once")
    return dict(held=LIMIT, rejected=1, replacement=1, split=sorted(split.values()))


async def credit(peer, held, row):
    # Fixed-length uploads reserve two bytes each before the handler runs.
    # Wait for the asynchronous charge or refund, without reissuing any offer.
    wanted = run.BUDGET - 2 * held
    async with asyncio.timeout(1):
        while True:
            await peer.open()
            peer.writer.write(b"GET /free HTTP/1.1\r\nHost: a\r\n\r\n")
            status, head = await peer.head()
            if status != 200:
                raise ValueError(f"credit query returned {status}")
            size = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
            available = int(await peer.reader.readexactly(size))
            row["last_free"] = available
            if b"connection: close" in head:
                peer.close()
            if available == wanted:
                row["free"].append(available)
                return
            await asyncio.sleep(.005)


async def probe(port, target, status, body, row):
    peer = run.Peer(port)
    try:
        await peer.open()
        peer.writer.write(b"GET /echo%s HTTP/1.1\r\nHost: wirelab.test\r\nConnection: close\r\n\r\n" % target)
        actual, head = await peer.head()
        row["gets"].append(actual)
        if actual != status or b"content-length: %d" % len(body) not in head.split(b"\r\n"):
            raise ValueError("unexpected GET status or length")
        if await peer.reader.readexactly(len(body)) != body or await peer.reader.read(1):
            raise ValueError("wrong GET response")
    finally:
        peer.close()


async def logged(log, count):
    async with asyncio.timeout(1):
        while log.read_text().count("\n") < count:
            await asyncio.sleep(.001)


async def release(i, peer, row):
    peer.writer.write(b"x")
    await admission.finish(peer, bytes([i]) + b"x", 200, [])
    # nginx can half-close the reply and wait for our FIN before logging.
    peer.close()
    row["checked"] += 1


async def sequence(origin, port, log, row):
    holders = [run.Peer(port) for _ in range(LIMIT)]
    observer = run.Peer(origin)

    async def hold(i, peer):
        await peer.open()
        peer.writer.write(b"POST /sum?%d HTTP/1.1\r\nHost: wirelab.test\r\nConnection: close\r\n"
                          b"Content-Length: 2\r\n\r\n" % i + bytes([i]))
        await peer.writer.drain()

    try:
        await credit(observer, 0, row)
        await asyncio.gather(*(hold(i, peer) for i, peer in enumerate(holders)))
        await credit(observer, LIMIT, row)
        await probe(port, b"?busy", 503, b"busy\n", row)
        await logged(log, 1)
        await credit(observer, LIMIT, row)
        await release(0, holders[0], row)
        await logged(log, 2)
        await credit(observer, LIMIT - 1, row)
        await probe(port, b"?fresh", 200, b"?fresh", row)
        await logged(log, 3)
        await credit(observer, LIMIT - 1, row)
        await asyncio.gather(*(release(i, holders[i], row) for i in range(1, LIMIT)))
        await logged(log, LIMIT + 2)
        await credit(observer, 0, row)
    finally:
        observer.close()
        for peer in holders:
            peer.close()


def check(name, nginx, row):
    with admission.origin_server(name, WORKERS, run.BUDGET, connections=CONNECTIONS) as (origin, _):
        with trial.edge(nginx, origin, template=TEMPLATE.read_text()) as (port, _, log):
            try:
                asyncio.run(asyncio.wait_for(sequence(origin, port, log, row), timeout=10))
            finally:
                text = log.read_text()
                row["log_rows"] = text.count("\n")
            row["proxy"] = check_log(text, origin)
    row["drained"] = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=run.SERVERS)
    parser.add_argument("nginx", type=Path)
    args = parser.parse_args()
    record = dict(server=args.server, **settings(args.server), nginx=sha256(args.nginx.read_bytes()).hexdigest(),
                  template=sha256(TEMPLATE.read_bytes()).hexdigest(), free=[], gets=[],
                  checked=0, drained=False)
    try:
        check(args.server, args.nginx, record)
    finally:
        print(json.dumps(record))
