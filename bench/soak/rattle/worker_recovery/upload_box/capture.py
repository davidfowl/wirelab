"""Count actual parks on the pinned, instrumented soak executable."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess

from bench.soak import run
from bench.soak.rattle.retention.fixed import Fixed, SLOTS
from .report import GAPS, STARTS, pace_order, schedule, validate, validate_paced


async def counts(peer):
    peer.writer.write(b"GET /boxes HTTP/1.1\r\nHost: a\r\n\r\n")
    status, head = await peer.head()
    if status != 200 or b"connection: close" in head:
        raise ValueError("bad counter response")
    length = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
    size, boxes, first, repeat, last = map(int, (await peer.reader.readexactly(length)).split())
    return [size, boxes, first, repeat, last]


async def paused(peer, observer):
    # On just one upload, observe two distinct amounts held before sending more.
    data, expected = run.UPLOADS[2]
    peer.writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\nContent-Length: %d\r\n\r\n" % len(data))
    stops = []
    sent = 0
    for cut in (16384, 32768):
        peer.writer.write(data[sent:cut])
        sent = cut
        async with asyncio.timeout(1.5):
            while True:
                row = await counts(observer)
                if row[-1] == cut:
                    stops.append(row)
                    break
                await asyncio.sleep(.002)
        await observer.get(b"/free", str(run.BUDGET - len(data)).encode())
    peer.writer.write(data[sent:])
    await peer.finish(*await peer.head(), b"%d %d" % (len(data), expected))
    return stops


async def wave(port, observer, case):
    n = SLOTS if case in ("fixed", "burst", "contended") else 1
    peers = [run.Peer(port) for _ in range(n)]
    clients = [run.Peer(port) for _ in range(run.STEADY)] if case == "contended" else []
    stops = []
    try:
        await asyncio.gather(*(p.open() for p in peers))
        sockets = [p.writer for p in peers]
        if case == "get":
            await peers[0].get(b"/echo?control", b"?control")
        elif case == "paused":
            stops = await paused(peers[0], observer)
        elif case in ("fixed", "contended"):
            traffic = Fixed(port, 0)
            await asyncio.gather(*(traffic.reserve(p) for p in peers))
            await observer.get(b"/free", b"0")
            await asyncio.gather(*(traffic.finish(p) for p in peers),
                                 *(traffic.client(p, i) for i, p in enumerate(clients)))
        elif case in ("burst", "single"):
            await asyncio.gather(*(p.upload(run.BIG, run.BIG_SUM, False) for p in peers))
        else:
            raise ValueError(case)
        await asyncio.gather(*(p.get(b"/echo?%d" % i, b"?%d" % i) for i, p in enumerate(peers)))
        if sockets != [p.writer for p in peers]:
            raise ValueError("successor changed connection")
        await observer.get(b"/free", str(run.BUDGET).encode())
        return stops
    finally:
        for peer in peers + clients:
            peer.close()


async def paced(port, observer, start):
    # Never wait for a counter before the next write in this series.
    data, expected = run.UPLOADS[2]
    if len(data) != 65536:
        raise ValueError("expected four 16 KiB writes")
    samples = []
    for gap in pace_order(start):
        peer = run.Peer(port)
        try:
            await peer.open()
            writer = peer.writer
            head = b"POST /sum HTTP/1.1\r\nHost: a\r\nContent-Length: 65536\r\n\r\n"
            for at in range(0, len(data), 16384):
                if at:
                    await asyncio.sleep(gap / 1000)
                writer.write((b"" if at else head) + data[at:at + 16384])
                await writer.drain()
            await peer.finish(*await peer.head(), b"%d %d" % (len(data), expected))
            await peer.get(b"/echo?next", b"?next")
            if peer.writer is not writer:
                raise ValueError("successor changed connection")
            await observer.get(b"/free", str(run.BUDGET).encode())
            samples.append(dict(gap_ms=gap, counters=await counts(observer)))
        finally:
            peer.close()
    return samples


async def exercise(port, child, start, mode):
    observer = run.Peer(port)
    try:
        async with asyncio.timeout(5):
            while child.poll() is None:
                try:
                    await observer.open()
                    break
                except ConnectionRefusedError:
                    await asyncio.sleep(.01)
            else:
                raise ValueError("startup failed")
        await observer.get(b"/free", str(run.BUDGET).encode())
        if mode == "paced":
            return await paced(port, observer, start)
        samples = []
        for case in schedule(start, mode == "contended"):
            async with asyncio.timeout(15):
                stops = await wave(port, observer, case)
                samples.append(dict(case=case, stops=stops, counters=await counts(observer)))
        return samples
    finally:
        observer.close()


def run_one(binary, start, mode):
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    cmd = [str(binary), str(port), str(run.WORKERS), str(run.BUDGET)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            rows = asyncio.run(asyncio.wait_for(exercise(port, child, start, mode), timeout=90))
            stdout, _ = child.communicate(timeout=8)
            if child.returncode or stdout != b"stopped\n":
                raise ValueError("expected graceful stop")
            return rows
        finally:
            if child.poll() is None:
                child.kill()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--contended", dest="mode", action="store_const", const="contended")
    group.add_argument("--paced", dest="mode", action="store_const", const="paced")
    args = parser.parse_args()
    binary = args.binary.resolve()
    digest = sha256(binary.read_bytes()).hexdigest()
    launches = len(GAPS) if args.mode == "paced" else STARTS
    results = dict(sha256=digest, starts=[run_one(binary, i, args.mode) for i in range(launches)])
    if sha256(binary.read_bytes()).hexdigest() != digest:
        raise ValueError("executable changed")
    if args.mode == "paced":
        validate_paced(results)
    else:
        validate(results, args.mode == "contended")
    print(json.dumps(results, separators=(",", ":")).replace('},{"case"', '},\n{"case"'))
