"""Count TCP_NODELAY calls on a paused POST versus the same POST after a GET."""
from contextlib import ExitStack
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep

from conformance.run import HOST, TIMEOUT, child, equal, reply
from ..report import require
from ..resident_entry.paused import credit, request, sizes

STEP = 16384
HEADER, PREFIX, TAIL, LENGTH = request("fixed", STEP)
EXPECTED = b"%d %d" % (LENGTH, sizes.run.checksum(sizes.DATA[:LENGTH]))
GET = len(credit.FREE)


def events(folder):
    """Keep socket identity within one worker, ignoring EOF and other options."""
    workers = []
    for path in folder.glob("calls.*"):
        seen = []
        for line in path.read_text().splitlines():
            if "TCP_NODELAY" in line:
                match = re.fullmatch(r"setsockopt\((\d+)<TCP:.*>, SOL_TCP, TCP_NODELAY, \[1\], 4\)\s+= 0", line)
                require(match, "unexpected socket setting")
                seen.append((match[1], 0))
            elif "<TCP:" in line and not line.startswith("setsockopt("):
                match = re.fullmatch(r'read\((\d+)<TCP:.*>, ""(?:\.\.\.)?, (\d+)\)\s+= (\d+)', line)
                require(match and int(match[3]) <= int(match[2]), "unexpected TCP read")
                if int(match[3]):
                    seen.append((match[1], int(match[3])))
        if seen:
            workers.append(seen)
    require(len(workers) == 1, "expected a single worker")
    return workers[0]


def check(trace, warm):
    # Both sockets stay open. The first socket receives the POST and both
    # same-peer GETs. The second receives only the two credit markers.
    peer, marker = dict.fromkeys(fd for fd, _ in trace)
    read = markers = 0
    offsets = []
    resumed = set()
    head = len(HEADER) + warm * GET
    pauses = [head + STEP, head + 2 * STEP]
    for fd, size in trace:
        if fd == peer:
            if size:
                read += size
            else:
                offsets.append(read)
                if markers in (GET, 2 * GET) and read == pauses[markers // GET - 1]:
                    resumed.add(read)
        elif size:
            require(markers < 2 * GET and size <= GET - markers % GET, "marker length")
            equal(read, pauses[markers // GET], "credit marker position")
            markers += size
    equal(markers, 2 * GET, "marker bytes")
    equal(read, len(HEADER) + LENGTH + 2 * GET, "peer bytes")
    require(0 in offsets, "missing initial setting")
    later = [n for n in offsets if n]
    if warm:
        equal(later, [], "settings after GET began")
    else:
        equal(resumed, set(pauses), "settings after credit markers")
    return offsets


def observe(binary, warm):
    with socket.socket() as listener:
        listener.bind((HOST, 0))
        port = listener.getsockname()[1]
    with TemporaryDirectory() as temp:
        cmd = ["strace", "--kill-on-exit", "-ff", "-qq", "-s", "0", "-yy", "-o", str(Path(temp) / "calls"),
               "-e", "trace=read,readv,recvfrom,recvmsg,setsockopt", str(binary), str(port), "1", str(sizes.LIMIT)]
        with child(cmd, port, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc, proc.stdin:
            with ExitStack() as stack:
                peer = credit.connect(stack, port, proc)
                sock, reader = peer
                if warm:
                    equal(credit.available(peer), sizes.LIMIT, "initial credit")
                sock.sendall(HEADER)
                reply(reader, {"status": 100})
                sock.sendall(PREFIX)
                sleep(.05)
                other = credit.connect(stack, port, proc)
                equal(credit.available(other), sizes.LIMIT - LENGTH, "first pause")
                sock.sendall(TAIL[:STEP])
                sleep(.05)
                equal(credit.available(other), sizes.LIMIT - LENGTH, "second pause")
                sock.sendall(TAIL[STEP:])
                reply(reader, {"status": 200, "length": len(EXPECTED)}, EXPECTED)
                for _ in range(2 - warm):
                    equal(credit.available(peer), sizes.LIMIT, "successor credit")
                for client, stream in (peer, other):
                    client.shutdown(socket.SHUT_WR)
                    equal(stream.read(1), b"", "EOF")
            proc.stdin.close()
            equal(proc.wait(timeout=TIMEOUT), 0, "listener exit")
            equal(proc.stdout.read(), b"stopped\n", "drain")
        return events(Path(temp))


if __name__ == "__main__":
    binary = Path(sys.argv[1]).resolve(strict=True)
    digest = credit.digest(binary)
    equal(digest, credit.digest(binary.with_suffix(".verdict")), "published binary")
    print(digest, flush=True)
    for warm in (False, True, True, False):
        trace = observe(binary, warm)
        print("after GET" if warm else "first POST", check(trace, warm), flush=True)
