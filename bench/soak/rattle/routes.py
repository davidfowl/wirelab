"""Check native Rattle's mixed-load adapter before timing it."""
import asyncio
import socket
import subprocess

from bench.soak import run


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
    run.require_native()
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    command = [*run.SERVERS["Rattle"], str(port), str(run.WORKERS), str(run.BUDGET)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            asyncio.run(asyncio.wait_for(routes(port, child), timeout=15))
            output, _ = child.communicate(timeout=10)
            if child.returncode or output != b"stopped\n":
                raise AssertionError(f"unexpected shutdown ({child.returncode})")
        finally:
            if child.poll() is None:
                child.kill()
    print("Native Rattle routes, shared credit, connection reuse and graceful stop passed")


if __name__ == "__main__":
    main()
