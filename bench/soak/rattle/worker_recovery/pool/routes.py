"""Exercise the capped return trace and distinguish vector reuse from admission."""
import argparse
import asyncio
from pathlib import Path
import socket
import subprocess

from bench.soak import run
from ...retention.fixed import Fixed


async def exercise(port, child):
    probe = run.Peer(port)
    uploads = [run.Peer(port) for _ in range(3)]
    fixed = Fixed(port, 0)

    async def state(idle, hits, charged):
        await probe.get(b"/pool", b"%d %d" % (idle, hits))
        await probe.get(b"/free", str(run.BUDGET - charged * run.LARGEST).encode())

    try:
        async with asyncio.timeout(5):
            while child.poll() is None:
                try:
                    await probe.open()
                    break
                except ConnectionRefusedError:
                    await asyncio.sleep(.01)
            else:
                raise AssertionError("server exited during startup")
        await state(0, 0, 0)
        # Keep all three uploads open before allowing any callback to finish.
        # A nonzero hit during the three returns would invalidate this schedule.
        await asyncio.gather(*(fixed.reserve(peer) for peer in uploads))
        connections = [peer.writer for peer in uploads]
        await state(0, 0, 3)
        for peer in uploads:
            peer.writer.write(run.BIG[:-1])
        await asyncio.gather(*(peer.writer.drain() for peer in uploads))
        for i, peer in enumerate(uploads):
            peer.writer.write(run.BIG[-1:])
            await peer.finish(*await peer.head(), b"%d %d" % (run.LARGEST, run.BIG_SUM))
            # Serialize with the end of output on this particular worker.
            await peer.get(b"/echo?returned", b"?returned")
            if connections[i] is None or peer.writer is not connections[i]:
                raise AssertionError("connection replaced before return marker")
            await state(min(i + 1, 2), 0, 2 - i)

        peer = uploads[0]
        original = peer.writer
        # Admission and Continue alone must leave the two idle vectors alone.
        await fixed.reserve(peer)
        await state(2, 0, 1)
        await fixed.finish(peer)
        await peer.get(b"/echo?fixed", b"?fixed")
        await state(2, 1, 0)
        other = run.BIG[:-1] + b"x"
        await peer.upload(other, run.checksum(other), True)
        await peer.get(b"/echo?chunked", b"?chunked")
        await state(2, 2, 0)
        # The empty chunked control receives Continue but never takes a
        # vector, even though the budget charged a full grant.
        await peer.upload(b"", 0, True)
        await peer.get(b"/echo?empty", b"?empty")
        await state(2, 2, 0)
        # A small fixed request never takes a vector. A tiny chunked
        # request takes one on positive data but cannot return it.
        await peer.upload(b"y", ord("y"), False)
        await peer.get(b"/echo?small", b"?small")
        await state(2, 2, 0)
        await peer.upload(b"z", ord("z"), True)
        await peer.get(b"/echo?tiny", b"?tiny")
        await state(1, 3, 0)
        # A returned vector does not release admission credit. Request a
        # response larger than the socket queues and pause after one block.
        size = 16 << 20
        peer.writer.write(b"POST /bytes/%d HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n"
                          b"Content-Length: %d\r\n\r\n" % (size, run.LARGEST))
        if (await peer.head())[0] != 100:
            raise AssertionError("missing output control grant")
        peer.writer.write(run.BIG)
        await peer.writer.drain()
        status, head = await peer.head()
        if status != 200 or b"content-length: %d\r\n" % size not in head:
            raise AssertionError("wrong output control response")
        block = 16 << 10
        for at in range(0, size, block):
            offset = at % 251
            if await peer.reader.readexactly(block) != run.PATTERN[offset:offset + block]:
                raise AssertionError("incorrect output block")
            if at == 0:
                await state(1, 4, 1)
        await peer.get(b"/echo?complete", b"?complete")
        await state(1, 4, 0)
        if original is None or peer.writer is not original:
            raise AssertionError("connection replaced")
    finally:
        probe.close()
        for peer in uploads:
            peer.close()


def main(binary):
    run.SERVERS["Rattle"] = [str(binary.absolute())]
    run.require_native()
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
    cmd = [*run.SERVERS["Rattle"], str(port), str(run.WORKERS), str(run.BUDGET)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            asyncio.run(asyncio.wait_for(exercise(port, child), timeout=30))
            out, _ = child.communicate(timeout=10)
            if child.returncode or out != b"stopped\n":
                raise AssertionError("graceful stop failed")
        finally:
            if child.poll() is None:
                child.kill()
    print("Three overlapping uploads, two idle slots, four hits, output credit and graceful stop passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    main(parser.parse_args().binary)
