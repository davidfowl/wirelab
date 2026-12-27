"""Make a single worker answer a second connection before the upload tail."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import sleep

from conformance.run import child, equal, HOST, reply, TIMEOUT
from ..last_growth import sizes
from ..parked_collect import maps
from ..report import require
from ..room.eight.refund.parked import capture as credit
from ..shared_stage.probe import UNIT
from ..visit.probe import spans
from .capture import ARMS

# Large fixed and charged chunked with the same received bytes. Also
# include the largest grant still eligible for the local class.
SMALL = 258048
LARGE = 300000
CASES = [(kind, n) for kind in ("fixed", "chunk") for n in (16383, 16384, 32768)] + [("small", 16384)]


def request(kind, n):
    length = SMALL if kind == "small" else LARGE
    chunk = kind == "chunk"
    header = credit.HEADS["chunks"] if chunk else credit.POST % (b"Content-Length: %d" % length)
    data = sizes.DATA[:length]
    prefix = (b"%x\r\n" % length if chunk else b"") + data[:n]
    tail = data[n:] + (b"\r\n0\r\n\r\n" if chunk else b"")
    return header, prefix, tail, length


def observe(app, kind, n, folder):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    cmd = ["strace", "--kill-on-exit", "-ff", "-qq", "-s", "0", "-yy", "-o", str(folder / "calls"),
           "-e", "trace=read,readv,recvfrom,recvmsg,mmap,mremap,munmap",
           str(app.resolve()), str(port), "1", str(sizes.LIMIT)]
    header, prefix, tail, length = request(kind, n)
    expected = b"%d %d" % (length, sizes.run.checksum(sizes.DATA[:length]))
    with child(cmd, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
        with ExitStack() as stack:
            peer = credit.connect(stack, port, proc)
            sender, reader = peer
            sender.sendall(header)
            reply(reader, {"status": 100})
            sender.sendall(prefix)
            sleep(.05)
            # No other worker can answer this before the first one leaves.
            other = credit.connect(stack, port, proc)
            held = credit.available(other)
            sender.sendall(tail)
            reply(reader, {"status": 200, "length": len(expected)}, expected)
            released = credit.available(peer)
            for client, stream in (peer, other):
                client.shutdown(socket.SHUT_WR)
                equal(stream.read(1), b"", "EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "listener exit")
        equal(proc.stdout.read(), b"stopped\n", "drain")
    return dict(kind=kind, prefix=n, held=held, released=released, result=expected.decode(),
                reads=list(spans(folder)), maps=list(maps.mappings(folder)))


def check(row, arm, digest, case):
    kind, n = case
    require((row["arm"], row["sha256"], row["kind"], row["prefix"]) ==
            (arm, digest, kind, n), "paused trial")
    header, prefix, tail, length = request(kind, n)
    charge = sizes.LIMIT if kind == "chunk" else length
    require((row["held"], row["released"]) == (sizes.LIMIT - charge, sizes.LIMIT), "paused charge")
    require(row["result"] == f"{length} {sizes.run.checksum(sizes.DATA[:length])}", "body")
    reads = row["reads"]
    offset = 0
    ends = []
    for offered, got in reads:
        require(type(got) is int and type(offered) is int and 0 < got <= offered, "read")
        offset += got
        ends.append(offset)
    start = len(header) + len(prefix)
    require(len(header) in ends and start in ends and start + len(credit.FREE) in ends
            and offset - len(credit.FREE) in ends
            and offset == start + 2 * len(credit.FREE) + len(tail), "pause or successor")
    maps.check(row["maps"], reads)
    # Record every mapping. On a fresh, one-worker listener the first
    # 512 KiB mapping should move to the paused offset on promotion.
    units = [at for at, op, size, _ in row["maps"] if op == "mmap" and size == UNIT]
    early = [at for at in units if at <= start + len(credit.FREE)]
    promote = arm == "handoff" and charge > SMALL and n >= 16384
    require(early == ([start] if promote else []), "park mapping")
    return early


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arm in ARMS:
        parser.add_argument(arm, type=Path)
    args = parser.parse_args()
    for arm in ARMS:
        app = getattr(args, arm)
        digest, = credit.pins("Rattle", app)
        for case in CASES:
            with TemporaryDirectory() as root:
                row = dict(arm=arm, sha256=digest, **observe(app, *case, Path(root)))
            print(json.dumps(row, separators=(",", ":")), flush=True)
            require(credit.pins("Rattle", app) == [digest], "changed build")
            check(row, arm, digest, case)
