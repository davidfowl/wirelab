"""Check native Rattle's mixed-load adapter before timing it."""
import asyncio

from bench.soak import run
from bench.soak.origin import CONNECTIONS, admission
from conformance import writer_pressure


async def routes(port, child):
    peer, observer = run.Peer(port), run.Peer(port)
    try:
        async with asyncio.timeout(5):
            while child.poll() is None:
                try:
                    await peer.open()
                    break
                except ConnectionRefusedError:
                    await asyncio.sleep(.01)
            else:
                raise RuntimeError(f"listener exited during startup ({child.returncode})")

        writer, reader = peer.writer, peer.reader
        free = str(run.BUDGET).encode()
        await peer.get(b"/free", free)
        await peer.get(b"/echo?123456789", b"?123456789")
        for size in (0, 1, 16383, 16384, 16385, 1_000_000):
            await peer.get(b"/bytes/%d" % size, run.PATTERN[:size])
        for chunked in (False, True):
            await peer.upload(*run.UPLOADS[-1], chunked)

        # A second connection must see the full charge while the first
        # waits to send its chunk. The next GET checks reuse after release.
        writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n"
                     b"Transfer-Encoding: chunked\r\n\r\n")
        if (await peer.head())[0] != 100:
            raise AssertionError("missing Continue")
        await observer.get(b"/free", str(run.BUDGET - run.LARGEST).encode())
        writer.write(b"1\r\nx\r\n0\r\n\r\n")
        await peer.finish(*await peer.head(), b"1 120")
        await peer.get(b"/settle", b"")
        await peer.get(b"/free", free)
        if peer.writer is not writer:
            raise AssertionError("primary connection was replaced")
        writer.write_eof()
        if await reader.read(1):
            raise AssertionError("unexpected trailing bytes")
    finally:
        peer.close()
        observer.close()


def main():
    with admission.origin_process("Rattle", run.WORKERS, run.BUDGET) as (port, child):
        asyncio.run(asyncio.wait_for(routes(port, child), timeout=15))

    # #9. One stalled reader must leave the only worker available to
    # another client. Check both resumption and the original write deadline.
    with admission.origin_server("Rattle", 1, run.BUDGET, connections=CONNECTIONS) as (port, _):
        for expires in (False, True):
            row = writer_pressure.trial((writer_pressure.HOST, port), expires)
            print(f"One worker ({row['mode']}), independent GET {row['independent_ms']} ms")
    print("Native Rattle routes, shared credit, connection reuse and graceful stop passed")


if __name__ == "__main__":
    main()
