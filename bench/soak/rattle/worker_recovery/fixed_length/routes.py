"""Check delayed fixed uploads on each native Rattle soak build (#257)."""
import argparse
import asyncio
from pathlib import Path
import socket
import subprocess

from bench.soak import run
from bench.soak.rattle import routes


async def check(port, child):
    # Includes startup, chunked admission, and the normal upload routes.
    await routes.routes(port, child)
    peer, observer = run.Peer(port), run.Peer(port)
    try:
        await peer.open()
        writer = peer.writer
        for size in (0, 1, 8191, 8192, 8193, 16385, 300_000):
            data = run.PATTERN[1:size + 1]
            expect = b"Expect: 100-continue\r\n" if size else b""
            writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\n%sContent-Length: %d\r\n\r\n"
                         % (expect, size))
            if size:
                if (await peer.head())[0] != 100:
                    raise AssertionError(f"missing Continue for {size} bytes")
                charged = str(run.BUDGET - size).encode()
                await observer.get(b"/free", charged)
                # Pause after one byte and at the read-buffer boundary.
                # TCP may combine writes, so these are sender splits only.
                start = 0
                for end in (1, 8192, size):
                    if end > size or end <= start:
                        continue
                    writer.write(data[start:end])
                    await writer.drain()
                    if end < size:
                        await observer.get(b"/free", charged)
                    start = end
            await peer.finish(*await peer.head(), b"%d %d" % (size, run.checksum(data)))
            marker = b"?fixed-%d" % size
            await peer.get(b"/echo" + marker, marker)
            if peer.writer is not writer:
                raise AssertionError(f"connection replaced after {size} bytes")
            await observer.get(b"/free", str(run.BUDGET).encode())
    finally:
        peer.close()
        observer.close()


def main(binary):
    run.SERVERS["Rattle"] = [str(binary.absolute())]
    run.require_native()
    with socket.create_server(("127.0.0.1", 0)) as probe:
        port = probe.getsockname()[1]
    command = [*run.SERVERS["Rattle"], str(port), str(run.WORKERS), str(run.BUDGET)]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        try:
            asyncio.run(asyncio.wait_for(check(port, child), timeout=15))
            output, _ = child.communicate(timeout=10)
            if child.returncode or output != b"stopped\n":
                raise AssertionError(f"unexpected shutdown ({child.returncode})")
        finally:
            if child.poll() is None:
                child.kill()
    print(f"{binary.name} passed delayed fixed uploads, credit return and connection reuse")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", nargs="+", type=Path)
    for binary in parser.parse_args().binaries:
        main(binary)
