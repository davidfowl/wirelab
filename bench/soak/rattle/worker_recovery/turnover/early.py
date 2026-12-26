"""Three upload grants need not cause three allocations. Exercise early reuse on TCP."""
import argparse
import asyncio
from pathlib import Path
import socket
import subprocess

from bench.soak import run
from bench.soak.rattle.retention.fixed import Fixed
from ..report import require
from .measure import counts


async def exercise(port, child):
    probe = run.Peer(port)
    peers = [run.Peer(port) for _ in range(3)]
    first, second, third = peers
    fixed = Fixed(port, 0)

    async def state(idle, hits, charged):
        await probe.get(b"/pool", b"%d %d" % (idle, hits))
        await probe.get(b"/free", str(run.BUDGET - charged * run.LARGEST).encode())

    try:
        while child.poll() is None:
            try:
                await probe.open()
                break
            except ConnectionRefusedError:
                await asyncio.sleep(.01)
        else:
            raise AssertionError("unexpected server exit")
        await asyncio.gather(*(fixed.reserve(p) for p in peers))
        original = [p.writer for p in peers]
        await state(0, 0, 3)
        await fixed.finish(first)
        await first.get(b"/echo?first", b"?first")
        await state(1, 0, 2)

        # A single positive slice takes the returned vector. Hold the rest
        # until the third checkout and return are visible to the observer.
        second.writer.write(run.BIG[:1])
        while True:
            observed = await counts(probe, True)
            if observed == (0, 1):
                break
            require(observed == (1, 0), "unexpected checkout")
            await asyncio.sleep(.005)
        await state(0, 1, 2)
        await fixed.finish(third)
        await third.get(b"/echo?third", b"?third")
        await state(1, 1, 1)

        second.writer.write(run.BIG[1:])
        await second.writer.drain()
        await second.finish(*await second.head(), b"%d %d" % (run.LARGEST, run.BIG_SUM))
        await second.get(b"/echo?second", b"?second")
        await state(2, 1, 0)
        require(all(p.writer is w for p, w in zip(peers, original, strict=True)), "lost socket")
    finally:
        for p in [*peers, probe]:
            p.close()


def main(binary):
    run.SERVERS["Rattle"] = [str(binary.absolute())]
    run.require_native()
    with socket.create_server(("127.0.0.1", 0)) as sock:
        port = sock.getsockname()[1]
    command = [*run.SERVERS["Rattle"], str(port), str(run.WORKERS), str(run.BUDGET)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            asyncio.run(asyncio.wait_for(exercise(port, child), timeout=15))
            out, _ = child.communicate(timeout=10)
            require(child.returncode == 0 and out == b"stopped\n", "unexpected stop")
        finally:
            if child.poll() is None:
                child.kill()
    print("Three simultaneous grants, one reuse, two idle buffers and full credit")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pool", type=Path)
    main(parser.parse_args().pool)
