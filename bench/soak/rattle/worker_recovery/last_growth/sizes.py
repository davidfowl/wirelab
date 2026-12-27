"""Compare final Vec capacities on the native /sum route. Redirect stdout to CSV."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import socket
import subprocess
import sys

from bench.soak import run
from conformance.run import HOST, TIMEOUT, child, equal, reply
from ..room.eight.refund.parked import capture as credit

HEADER = ["chunked", "length", "cut", "checksum", "ordinary", "capped"]
LIMIT = run.LARGEST
DATA = run.PATTERN * 2
RECORDED = Path(__file__).with_name("sizes.csv")
PINS = (
    "d3c44e48986bb3c42482670be4382e095dbb97a6bc130960dbf185c5fe35b61d",
    "25c34977144c9dd261af2f5279ac9a1aa97e7a0fd290f5298e2a492ce313a161",
)


def cases():
    splits = [(n, 0) for n in (0, 1, 7, 8, 9)]
    for edge in (8192, 16384, 65536, 131072, LIMIT):
        splits.extend((edge + d, edge // 2 + d) for d in (-1, 0, 1) if edge + d <= LIMIT)
    splits.append((LIMIT, LIMIT // 2 + 1))
    sums = {n: run.checksum(DATA[:n]) for n in dict(splits)}
    return [(chunks, n, cut, sums[n]) for chunks in (0, 1) for n, cut in splits]


def send(peer, observer, chunks, n, cut, checksum):
    sock, reader = peer
    field = b"Transfer-Encoding: chunked" if chunks else b"Content-Length: %d" % n
    head = credit.POST if n else b"POST /sum HTTP/1.1\r\nHost: a\r\n%s\r\n\r\n"
    sock.sendall(head % field)
    if n:
        reply(reader, {"status": 100})

    def part(data):
        return b"%x\r\n" % len(data) + data + b"\r\n" if chunks and data else data

    if cut:
        sock.sendall(part(DATA[:cut]))
        # Withhold the tail until another socket gets a reply. TCP chooses read sizes.
        equal(credit.available(observer), 0 if chunks else LIMIT - n, "held credit")
    sock.sendall(part(DATA[cut:n]) + (b"0\r\n\r\n" if chunks else b"") + credit.FREE)
    result = b"%d %d" % (n, checksum)
    reply(reader, {"status": 200, "length": len(result)}, result)
    free = str(LIMIT).encode()
    reply(reader, {"status": 200, "length": len(free)}, free)


def collect(binary, plan):
    with socket.socket() as probe:
        probe.bind((HOST, 0))
        port = probe.getsockname()[1]
    command = [str(binary.resolve()), str(port), "1", str(LIMIT)]
    pipe = subprocess.PIPE
    with child(command, port, stdin=pipe, stdout=pipe, stderr=pipe) as proc, proc.stdin, proc.stderr:
        with ExitStack() as stack:
            peer = credit.connect(stack, port, proc)
            observer = credit.connect(stack, port, proc)
            for case in plan:
                send(peer, observer, *case)
            peer[0].shutdown(socket.SHUT_WR)
            equal(peer[1].read(1), b"", "successor EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "server exit")
        equal(proc.stdout.read(), b"stopped\n", "drain")
        capacities = []
        for line, (_, n, _, _) in zip(proc.stderr, plan, strict=True):
            tag, size, capacity = line.split()
            equal((tag, int(size)), (b"body", n), "diagnostic")
            capacities.append(int(capacity))
        return capacities


def verify(rows, plan):
    for row, case in zip(rows, plan, strict=True):
        chunks, n, cut, checksum, ordinary, capped = map(int, row)
        equal((chunks, n, cut, checksum), case, "upload")
        if min(ordinary, capped) < n:
            raise ValueError(f"undersized capacity for {case}")
        # A growth starts with less than n slots and can at most
        # double that capacity, subject to the eight-slot minimum.
        if max(ordinary, capped) > (max(8, 2 * n - 1) if n else 0):
            raise ValueError(f"capacity beyond vector growth for {case}")
        if not chunks:
            equal(capped, max(8, n) if n else 0, f"fixed capacity for {case}")


def capture(ordinary, capped):
    plan = cases()
    arms = (ordinary, capped)
    pins = [credit.pins("Rattle", arm)[0] for arm in arms]
    equal(len(set(pins)), 2, "distinct native builds")
    rows = [(*case, a, b) for case, a, b in zip(plan, *(collect(arm, plan) for arm in arms), strict=True)]
    equal([credit.pins("Rattle", arm)[0] for arm in arms], pins, "unchanged binaries")
    verify(rows, plan)
    print("# sha256", *pins)
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(HEADER)
    writer.writerows(rows)


def replay(path):
    with path.open() as source:
        marker, algorithm, a, b = source.readline().split()
        equal((marker, algorithm), ("#", "sha256"), "pins")
        equal(len({bytes.fromhex(x) for x in (a, b) if len(x) == 64}), 2, "distinct digests")
        if path.resolve() == RECORDED.resolve():
            equal((a, b), PINS, "diagnostic builds")
        rows = csv.reader(source)
        equal(next(rows), HEADER, "schema")
        verify(rows, cases())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, nargs="*")
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay and not args.binary:
        replay(args.replay)
    elif not args.replay and len(args.binary) == 2:
        capture(*args.binary)
    else:
        parser.error("supply ORDINARY CAPPED or --replay CSV")
