"""Check the native collector on either side of the small-block boundary."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import socket
import subprocess
import sys

from bench.soak import run
from conformance.run import HOST, TIMEOUT, child, equal, fields, line, read_exact, reply
from ..last_growth import sizes
from ..report import require
from ..room.eight.refund.parked import capture as credit

HERE = Path(__file__).parent
SMALL = 258048
HEADER = ("chunked", "length", "ordinary", "fit")


def cases():
    return [(chunked, n) for chunked in (0, 1) for n in
            (0, 1, 8192, 129024, 129025, SMALL - 1, SMALL, SMALL + 1, 524288, sizes.LIMIT)]


def prompt(peer, chunked, n, checksum):
    sock, reader = peer
    field = b"Transfer-Encoding: chunked" if chunked else b"Content-Length: %d" % n
    head = b"POST /capacity HTTP/1.1\r\nHost: a\r\n%s\r\n\r\n" % field
    data = sizes.DATA[:n]
    if chunked:
        # Exercise buffered appends as well as the large fixed direct path.
        data = b"".join(b"%x\r\n%s\r\n" % (len(chunk), chunk)
                        for chunk in (data[i:i + 4096] for i in range(0, n, 4096))) + b"0\r\n\r\n"
    sock.sendall(head + data + credit.FREE)
    equal(line(reader)[:13], b"HTTP/1.1 200 ", "capacity response")
    headers = fields(reader)
    equal(headers.get(b"transfer-encoding"), None, "capacity coding")
    length, = headers[b"content-length"]
    require(length.isdigit() and 3 <= int(length) <= 24, "probe length")
    body = read_exact(reader, int(length))
    count, cap = map(int, body.split())
    equal(count, n, "body size")
    free = str(sizes.LIMIT).encode()
    reply(reader, {"status": 200, "length": len(free)}, free)
    # A separate exchange checks the same body through the checksum handler.
    sock.sendall(head.replace(b"/capacity", b"/sum") + data + credit.FREE)
    result = b"%d %d" % (n, checksum)
    reply(reader, {"status": 200, "length": len(result)}, result)
    reply(reader, {"status": 200, "length": len(free)}, free)
    return cap


def collect(binary):
    sums = {n: run.checksum(sizes.DATA[:n]) for n in {n for _, n in cases()}}
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    command = [str(binary.resolve()), str(port), "1", str(sizes.LIMIT)]
    pipe = subprocess.PIPE
    with child(command, port, stdin=pipe, stdout=pipe) as proc, proc.stdin:
        with ExitStack() as stack:
            peer = credit.connect(stack, port, proc)
            results = [prompt(peer, kind, n, sums[n]) for kind, n in cases()]
            peer[0].shutdown(socket.SHUT_WR)
            equal(peer[1].read(1), b"", "EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "drained")
    return results


def verify(rows):
    for row, case in zip(rows, cases(), strict=True):
        chunked, n, ordinary, fit = map(int, row)
        equal((chunked, n), case, "case")
        upper = max(8, 2 * n - 1) if n else 0
        lower = max(n, 8) if n else 0
        require(lower <= ordinary <= upper, "ordinary capacity")
        require(lower <= fit <= sizes.LIMIT, "candidate bounds")
        if n <= SMALL // 2:
            require(fit <= upper, "tiny preallocation")
        elif n > SMALL:
            require(fit == (sizes.LIMIT if chunked else n), "large allocation class")
        elif fit > SMALL:
            require(chunked and fit == sizes.LIMIT, "unexpected class")


def capture(apps):
    pins = [credit.pins("Rattle", app)[0] for app in apps]
    require(len(set(pins)) == 2, "same binary")
    rows = [(*case, a, b) for case, a, b in zip(cases(), *(collect(app) for app in apps), strict=True)]
    equal([credit.pins("Rattle", app)[0] for app in apps], pins, "changed binary")
    print("# sha256", *pins)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(rows)
    verify(rows)


def replay():
    with (HERE / "capacity.csv").open() as f:
        equal(f.readline().split(), ["#", "sha256", *(HERE / "sha256").read_text().split()], "digests")
        rows = csv.reader(f)
        equal(tuple(next(rows)), HEADER, "schema")
        verify(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, nargs=2, metavar=("ORDINARY", "FIT"))
    args = parser.parse_args()
    if args.capture:
        capture(args.capture)
    else:
        replay()
