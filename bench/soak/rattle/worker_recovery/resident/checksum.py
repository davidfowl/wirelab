"""Verify the streaming checksum with nonuniform data on both native adapters."""
import argparse
import asyncio
from pathlib import Path
import socket
import subprocess

from bench.soak import run
from ..report import require


async def split(peer, reset):
    # Two one-byte chunks force two nonempty reads on this RequestBody.
    # Fold.lean gives both exact outcomes for this input.
    peer.writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\nTransfer-Encoding: chunked\r\n\r\n"
                      b"1\r\n\x01\r\n1\r\n\x02\r\n0\r\n\r\n")
    await peer.finish(*await peer.head(), b"2 2" if reset else b"2 33")
    await peer.get(b"/echo?split", b"?split")


async def check(port, child, sizes, reset):
    peer = run.Peer(port)
    try:
        while child.poll() is None:
            try:
                await peer.open()
                break
            except ConnectionRefusedError:
                await asyncio.sleep(.01)
        else:
            raise AssertionError("unexpected server exit")
        owner = peer.writer
        await split(peer, reset)
        require(peer.writer is owner, "lost split successor")
        if reset:
            # A reset is invisible in the all-zero timed upload.
            await peer.upload(run.BIG, run.BIG_SUM, True)
            require(peer.writer is owner, "lost zero upload")
            return
        for size, payload, expected in sizes:
            for chunked in (False, True):
                await peer.upload(payload, expected, chunked)
                marker = b"?%d-%d" % (size, chunked)
                await peer.get(b"/echo" + marker, marker)
                require(peer.writer is owner, "replaced connection")
        await peer.get(b"/free", str(run.BUDGET).encode())
        require(peer.writer is owner, "lost final query")
    finally:
        peer.close()


def main(binaries, reset=None):
    # The timed 4 MiB payload is all zero. Cross both sides of the
    # handler block and the driver's 40,000-byte chunk boundary.
    pattern = run.PATTERN * 2
    sizes = []
    for size in (1, 16_383, 16_384, 16_385, 39_999, 40_000, 40_001, run.LARGEST):
        data = pattern[1:size + 1]
        require(len(data) == size, "pattern length")
        sizes.append((size, data, run.checksum(data)))
    digests = set()
    if reset:
        binaries.append(reset)
    for binary in binaries:
        run.SERVERS["Rattle"] = [str(binary.absolute())]
        digests.add(run.require_native())
        with socket.create_server(("127.0.0.1", 0)) as probe:
            port = probe.getsockname()[1]
        command = [*run.SERVERS["Rattle"], str(port), str(run.WORKERS), str(run.BUDGET)]
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            try:
                asyncio.run(asyncio.wait_for(check(port, child, sizes, binary == reset), timeout=30))
                out, _ = child.communicate(timeout=10)
                require(child.returncode == 0 and out == b"stopped\n", "unexpected stop")
            finally:
                if child.poll() is None:
                    child.kill()
    require(len(digests) == len(binaries), "expected distinct builds")
    print("Both builds verified 17 uploads and 17 successors each on one connection")
    if reset:
        print("Reset build passed the 4 MiB zero upload and returned 2 instead of 33 on split input")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("stream", type=Path)
    parser.add_argument("--reset", type=Path, help="optional reset-per-read negative control")
    args = parser.parse_args()
    main([args.baseline, args.stream], args.reset)
