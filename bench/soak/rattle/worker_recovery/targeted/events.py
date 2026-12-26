"""Check cleanup at native connection retirement on the diagnostic adapter."""
import argparse
import asyncio
import csv
import os
from pathlib import Path
import select
import socket
import subprocess
import sys
from time import monotonic

from bench.soak import run
from ..report import require
from ..turnover.measure import payloads

FULL = run.LARGEST
FIXED = (FULL, False)
CHUNKS = (FULL, True)
# Each inner tuple describes the uploads on one connection. Every connection
# ends with an echo and a credit query while it can still serve requests.
CASES = {
    "reconnect": ((), ()),
    "fixed_tiny": (((1, False),),),
    "chunks_tiny": (((1, True),),),
    "fixed_short": (((FULL - 1, False),),),
    "chunks_short": (((FULL - 1, True),),),
    "fixed_full": ((FIXED,),),
    "chunks_full": ((CHUNKS,),),
    "repeated": ((FIXED, CHUNKS),),
    "separate": ((FIXED,), (CHUNKS,)),
}


def summary(name, digest, observed):
    connections = CASES[name]
    uploads = [size for requests in connections for size, _ in requests]
    expected = sum(any(size == FULL for size, _ in requests) for requests in connections)
    require(observed == expected, f"{name} cleanup count")
    return dict(work=name, sha256=digest, connections=len(connections), uploads=len(uploads),
                content_bytes=sum(uploads), full=uploads.count(FULL), expected=expected, released=observed)


def verify(rows):
    digest = None
    for name, row in zip(CASES, rows, strict=True):
        digest = digest or row["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "digest")
        expected = summary(name, digest, int(row["released"]))
        require(row == {k: str(v) for k, v in expected.items()}, f"{name} event record")


def quiet(pipe):
    # The diagnostic flushes each line. Check the pipe directly so a buffered
    # reader cannot hide an early event or a second event on the same socket.
    require(not select.select([pipe], [], [], 0)[0], "unexpected cleanup or exit")


def released(pipe, timeout=10):
    limit = monotonic() + timeout
    data = b""
    while len(data) < len(b"released\n"):
        require(select.select([pipe], [], [], max(0, limit - monotonic()))[0], "missing cleanup")
        part = os.read(pipe.fileno(), 64)
        require(part and b"released\n".startswith(data + part), "unexpected event")
        data += part
    quiet(pipe)
    return 1


def bodies():
    # Distinct nonzero checksums on successive full uploads guard against
    # accidentally replaying the first response on a persistent connection.
    (first, a), (second, b), _ = payloads()
    values = {FULL: (first, a), 1: (first[:1], first[0])}
    short = first[:-1]
    values[len(short)] = (short, run.checksum(short))
    return values, (second, b)


async def exercise(name, port, child, content):
    values, second = content
    observed = full = 0
    for index, requests in enumerate(CASES[name]):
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
            needs_release = False
            for size, chunked in requests:
                data, checksum = second if size == FULL and full else values[size]
                await peer.upload(data, checksum, chunked)
                require(peer.writer is owner, "lost upload connection")
                if size == FULL:
                    full += 1
                    needs_release = True
            # RFC 9112 §9.3. Check continued use after the final upload before
            # causing retirement. Neither successful reply permits cleanup.
            marker = b"?retire-%d" % index
            await peer.get(b"/echo" + marker, marker)
            await peer.get(b"/free", str(run.BUDGET).encode())
            require(peer.writer is owner, "lost successor connection")
            quiet(child.stdout)
            owner.write_eof()
            require(not await peer.reader.read(1), "unexpected trailing bytes")
            if needs_release:
                observed += released(child.stdout)
            else:
                quiet(child.stdout)
        finally:
            peer.close()
    return observed


def measure(binary):
    content = bodies()
    original = run.SERVERS["Rattle"]
    run.SERVERS["Rattle"] = [str(binary.absolute())]
    rows = []
    try:
        digest = run.require_native()
        for name in CASES:
            with socket.create_server(("127.0.0.1", 0)) as probe:
                port = probe.getsockname()[1]
            command = [*run.SERVERS["Rattle"], str(port), str(run.WORKERS), str(run.BUDGET)]
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as child:
                try:
                    observed = asyncio.run(asyncio.wait_for(exercise(name, port, child, content), 30))
                    out, _ = child.communicate(timeout=10)
                    require(child.returncode == 0 and out == b"stopped\n", f"{name} extra event or bad stop")
                finally:
                    if child.poll() is None:
                        child.kill()
            require(run.require_native() == digest, "diagnostic changed")
            rows.append(summary(name, digest, observed))
    finally:
        run.SERVERS["Rattle"] = original
    writer = csv.DictWriter(sys.stdout, rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="?", help="native soak with flushed cleanup events")
    parser.add_argument("--check", type=Path, help="replay a saved diagnostic CSV")
    args = parser.parse_args()
    if args.check and not args.binary:
        with args.check.open() as stream:
            verify(csv.DictReader(stream))
        print(f"Verified {len(CASES)} cleanup scenarios")
    elif args.binary and not args.check:
        measure(args.binary)
    else:
        parser.error("provide the diagnostic binary or --check CSV")
