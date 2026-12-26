"""Compare final buffered body capacities on one connection per build. Write CSV to stdout."""
import argparse
import asyncio
import csv
from pathlib import Path
import socket
import subprocess
import sys

from bench.soak import run
from ..report import require


async def upload(peer, data, checksum, chunked, chunk_size):
    # No Expect. A fixed zero-length request receives no 100 Continue.
    framing = b"Transfer-Encoding: chunked" if chunked else b"Content-Length: %d" % len(data)
    peer.writer.write(b"POST /sum HTTP/1.1\r\nHost: a\r\n%s\r\n\r\n" % framing)
    if chunked:
        for at in range(0, len(data), chunk_size):
            part = data[at:at + chunk_size]
            peer.writer.write(b"%x\r\n%s\r\n" % (len(part), part))
        peer.writer.write(b"0\r\n\r\n")
    else:
        peer.writer.write(data)
    await peer.writer.drain()
    status, head = await peer.head()
    require(status == 200 and b"connection: close" not in head, "expected persistent /sum")
    length = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
    body = await peer.reader.readexactly(length)
    result, _, capacity = body.rpartition(b" ")
    require(result == b"%d %d" % (len(data), checksum) and capacity.isdigit(), "wrong /sum reply")
    return int(capacity)


async def check(port, child, cases, build, digest, chunk_size):
    peer = run.Peer(port)
    rows = []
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
        for data, checksum in cases:
            size = len(data)
            for chunked in (False, True):
                capacity = await upload(peer, data, checksum, chunked, chunk_size)
                charge = run.LARGEST if chunked else size
                require(capacity >= size, "body exceeds capacity")
                if build == "first":
                    require(capacity >= charge if size else capacity == 0, "first-slice capacity")
                marker = b"?%d-%d" % (size, chunked)
                await peer.get(b"/echo" + marker, marker)
                require(peer.writer is owner, "replaced connection")
                work = "chunks" if chunked else "fixed"
                rows.append((build, digest, work, size, checksum, charge, capacity))
        await peer.get(b"/free", str(run.BUDGET).encode())
        require(peer.writer is owner, "lost final query")
        return rows
    finally:
        peer.close()


def main(baseline, first, bounded=None, *, sizes=(0, 1, 40_001, 65_536, run.LARGEST), chunk_size=40_000):
    pattern = run.PATTERN * 2
    require(len(pattern) > run.LARGEST, "short test pattern")
    cases = []
    for size in sizes:
        data = pattern[1:size + 1]
        cases.append((data, run.checksum(data)))
    rows = []
    original = run.SERVERS["Rattle"]
    try:
        builds = {"baseline": baseline, "first": first}
        if bounded is not None:
            builds["bounded"] = bounded
        for build, path in builds.items():
            run.SERVERS["Rattle"] = [str(path.absolute())]
            digest = run.require_native()
            require(all(digest != row[1] for row in rows), "expected distinct builds")
            with socket.create_server(("127.0.0.1", 0)) as probe:
                port = probe.getsockname()[1]
            command = [*run.SERVERS["Rattle"], str(port), str(run.WORKERS), str(run.BUDGET)]
            with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
                try:
                    trial = check(port, child, cases, build, digest, chunk_size)
                    rows.extend(asyncio.run(asyncio.wait_for(trial, 30)))
                    out, _ = child.communicate(timeout=10)
                    require(child.returncode == 0 and out == b"stopped\n", "unexpected stop")
                finally:
                    if child.poll() is None:
                        child.kill()
    finally:
        run.SERVERS["Rattle"] = original
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("build", "sha256", "work", "size", "checksum", "charge", "capacity"))
    writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="native soak with capacity.patch")
    parser.add_argument("first", type=Path, help="native soak with first.patch and capacity.patch")
    args = parser.parse_args()
    main(args.baseline, args.first)
