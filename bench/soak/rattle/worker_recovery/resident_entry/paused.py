"""Make a single worker answer a second connection before the upload tail."""
from contextlib import ExitStack
import socket
import subprocess
from time import sleep

from conformance.run import child, equal, HOST, reply, TIMEOUT
from ..last_growth import sizes
from ..parked_collect import maps
from ..report import require
from ..room.eight.refund.parked import capture as credit
from ..shared_stage.probe import UNIT
from ..visit.probe import spans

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
            again = None
            if n == 16384:
                # A second pause at the original local boundary. With one
                # worker every marker must be serviced before the final tail.
                sender.sendall(tail[:16384])
                tail = tail[16384:]
                sleep(.05)
                again = credit.available(other)
            sender.sendall(tail)
            reply(reader, {"status": 200, "length": len(expected)}, expected)
            released = credit.available(peer)
            for client, stream in (peer, other):
                client.shutdown(socket.SHUT_WR)
                equal(stream.read(1), b"", "EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "listener exit")
        equal(proc.stdout.read(), b"stopped\n", "drain")
    return dict(kind=kind, prefix=n, held=held, again=again, released=released, result=expected.decode(),
                reads=list(spans(folder)), maps=list(maps.mappings(folder)))


def check(row, arm, digest, case):
    kind, n = case
    require((row["arm"], row["sha256"], row["kind"], row["prefix"]) ==
            (arm, digest, kind, n), "paused trial")
    header, prefix, tail, length = request(kind, n)
    charge = sizes.LIMIT if kind == "chunk" else length
    require((row["held"], row["released"]) == (sizes.LIMIT - charge, sizes.LIMIT), "paused charge")
    require(row["result"] == f"{length} {sizes.run.checksum(sizes.DATA[:length])}", "body")
    require(row["again"] == (row["held"] if n == 16384 else None), "second paused charge")
    reads = row["reads"]
    start = len(header) + len(prefix)
    marker = len(credit.FREE)
    pauses = [start]
    if n == 16384:
        pauses.append(start + marker + 16384)
    offset = 0
    ends = []
    for offered, got in reads:
        require(type(got) is int and type(offered) is int and 0 < got <= offered, "read")
        # A non-default offer before the old local crossing cannot
        # extend beyond it. A refill can still have the default width.
        if arm in ("previous", "handoff") and kind != "small" and offered != 8192:
            cursor = offset - sum(marker for at in pauses if at + marker <= offset)
            decoded = cursor - len(header) - (len(prefix) - n)
            if 0 <= decoded <= 32768:
                require(decoded + offered <= 32768, "direct crossing")
        offset += got
        ends.append(offset)
    require(len(header) in ends and all(at in ends and at + marker in ends for at in pauses)
            and offset - marker in ends and offset == start + (len(pauses) + 1) * marker + len(tail),
            "pause or successor")
    maps.check(row["maps"], reads)
    # Record every mapping. On a fresh, one-worker listener the first
    # 512 KiB mapping should move to the paused offset on promotion.
    units = [at for at, op, size, _ in row["maps"] if op == "mmap" and size == UNIT]
    early = [at for at in units if at <= pauses[-1] + marker]
    promote = arm == "handoff" and charge > SMALL and n >= 16384
    require(early == ([start] if promote else []), "park mapping")
    if arm in ("previous", "handoff"):
        require(len(units) == int(kind != "small") and not any(
            op == "mremap" for _, op, _, _ in row["maps"]), "stage mapping count")
    return early
