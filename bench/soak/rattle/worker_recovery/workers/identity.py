"""Two persistent sockets must increment separate, stable diagnostic slots."""
import argparse
import asyncio
from pathlib import Path
import socket
import subprocess

from bench.soak import run
from .measure import COUNT, query


async def check(port, child):
    first, second = run.Peer(port), run.Peer(port)

    async def counts():
        data = list(map(int, (await query(port, b"/settle?workers")).split()))
        if len(data) != 2 * COUNT:
            raise AssertionError("expected one pair per worker")
        return data[::2], data[1::2]

    try:
        async with asyncio.timeout(5):
            while child.poll() is None:
                try:
                    await first.open()
                    break
                except ConnectionRefusedError:
                    await asyncio.sleep(.01)
            else:
                raise AssertionError("unexpected exit")
        await second.open()
        owner_a, owner_b = first.writer, second.writer
        await first.get(b"/echo?a", b"?a")
        await first.get(b"/echo?aa", b"?aa")
        await second.get(b"/echo?b", b"?b")
        traffic, probes = await counts()
        if sorted(n for n in traffic if n) != [1, 2] or sum(probes) != 1:
            raise AssertionError("wrong first snapshot")
        a, b = traffic.index(2), traffic.index(1)
        await first.get(b"/free", str(run.BUDGET).encode())
        await second.get(b"/echo?bb", b"?bb")
        if first.writer is not owner_a or second.writer is not owner_b:
            raise AssertionError("original socket lost")
        traffic[b] += 1
        probes[a] += 1
        observed, checks = await counts()
        # One more snapshot arrives on a third socket while both remain held.
        if (observed != traffic or checks[a] != 1 or checks[b] or sum(checks) != 3
                or any(x < y for x, y in zip(checks, probes))):
            raise AssertionError("worker identity or probe attribution changed")
    finally:
        first.close()
        second.close()


def main(binary):
    run.SERVERS["Rattle"] = [str(binary.absolute())]
    run.require_native()
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    command = [*run.SERVERS["Rattle"], str(port), str(run.WORKERS), str(run.BUDGET)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            asyncio.run(asyncio.wait_for(check(port, child), timeout=15))
            out, _ = child.communicate(timeout=10)
            if child.returncode or out != b"stopped\n":
                raise AssertionError("unexpected stop")
        finally:
            if child.poll() is None:
                child.kill()
    print("Stable worker indices and separate probe counts passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    main(parser.parse_args().binary)
