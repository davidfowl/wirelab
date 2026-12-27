"""Observe a partially supplied upload while a second connection checks credit."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import socket
import subprocess
import sys
from time import monotonic_ns, sleep

from conformance.run import HOST, TIMEOUT, child, equal, reply
from . import compare
from ..burst.observer import _read
from ..report import require
from ..room.eight.refund.parked import capture as credit

HERE = Path(__file__).parent
ARMS = ("ordinary", "fit", "refund", "accepted")
LIMIT = credit.LARGEST
MODES = {"fixed": LIMIT, "chunk": LIMIT, "blocks": LIMIT, "one": 1 << 20}
STOPS = (0, 1, 8192, 65535, 65536, 65537, 129024, 129025, 131072,
         258047, 258048, 258049, 524288, 1048576, LIMIT - 1, LIMIT)
FIELDS = ("build", "sha256", "body", "sent", "free", "rss_kib", "vm_kib", "probe_ns")


def stops(mode):
    if mode == "one":
        return (0, 8192, 16384, 32768, 65536, 65537, (1 << 20) - 1, 1 << 20)
    return STOPS


def drain_client(sock):
    # Linux TIOCOUTQ counts queued bytes, including unacknowledged TCP data.
    # This only says what the peer kernel has received.
    from array import array
    import fcntl
    import termios

    remaining = array("i", [0])
    end = monotonic_ns() + 2_000_000_000
    while True:
        fcntl.ioctl(sock, termios.TIOCOUTQ, remaining, True)
        if remaining[0] == 0:
            return
        require(monotonic_ns() < end, "client queue did not drain")
        sleep(.001)


def trial(exe, mode, data, result, *, acked=False):
    limit = MODES[mode]
    require(len(data) == limit, "short payload")
    available = credit.CAPACITY - limit
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    cmd = [str(exe.resolve()), str(port), "1", str(credit.CAPACITY)]
    pipe = subprocess.PIPE
    with child(cmd, port, stdin=pipe, stdout=pipe) as proc, proc.stdin:
        with ExitStack() as stack:
            probe = credit.connect(stack, port, proc)
            peer = credit.connect(stack, port, proc)
            sock, reader = peer
            if acked:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            fixed = mode in ("fixed", "one")
            field = b"Content-Length: %d" % limit if fixed else b"Transfer-Encoding: chunked"
            sock.sendall(credit.POST % field)
            reply(reader, {"status": 100})
            if mode == "chunk":
                sock.sendall(b"%x\r\n" % limit)
            start = 0
            for stop in stops(mode):
                part = data[start:stop]
                if mode == "blocks":
                    part = b"".join(b"%x\r\n" % len(block) + block + b"\r\n"
                                    for block in (part[i:i+4096] for i in range(0, len(part), 4096)))
                sock.sendall(part)
                if acked:
                    drain_client(sock)
                if stop == limit:
                    if not fixed:
                        sock.sendall((b"\r\n" if mode == "chunk" else b"") + b"0\r\n\r\n")
                    reply(reader, {"status": 200, "length": len(result)}, result)
                else:
                    equal(credit.available(probe), available, "first paused balance")
                    sleep(.01)
                before = monotonic_ns()
                free = credit.available(peer if stop == limit else probe)
                elapsed = monotonic_ns() - before
                equal(free, credit.CAPACITY if stop == limit else available, "balance")
                path = Path("/proc") / str(proc.pid)
                rss, = _read(path / "smaps_rollup", b"Rss")
                vm, = _read(path / "status", b"VmSize")
                yield stop, free, rss, vm, elapsed
                start = stop
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "server exit")
        equal(proc.stdout.read(), b"stopped\n", "shutdown")


def archive_pins():
    pins = {}
    for folder, pair in ((HERE, compare.ARMS), (HERE / "refund", compare.REFUND),
                         (HERE / "accepted", compare.ACCEPTED)):
        for name, digest in zip(pair, (folder / "sha256").read_text().split(), strict=True):
            require(pins.setdefault(name, digest) == digest, "inconsistent builds")
    require(tuple(pins) == ARMS and len(set(pins.values())) == len(ARMS), "build pins")
    return pins


def capture(paths, *, acked=False):
    modes = {"one": MODES["one"]} if acked else MODES
    data = {n: (credit.PATTERN * 2)[:n] for n in set(modes.values())}
    results = {n: b"%d %d" % (n, credit.checksum(body)) for n, body in data.items()}
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(FIELDS)
    pins = [credit.pins("Rattle", path)[0] for path in paths]
    require(len(set(pins)) == len(ARMS), "distinct binaries")
    for name, exe, pin in zip(ARMS, paths, pins, strict=True):
        for mode, n in modes.items():
            for row in trial(exe, mode, data[n], results[n], acked=acked):
                writer.writerow((name, pin, mode, *row))
            equal(credit.pins("Rattle", exe), [pin], "executable changed")


def verify(rows, pins, *, report=False, acked=False):
    require(tuple(pins) == ARMS and len(set(pins.values())) == 4, "build pins")
    modes = ("one",) if acked else MODES
    expected = ((arm, mode, stop) for arm in ARMS for mode in modes for stop in stops(mode))
    for row, key in zip(rows, expected, strict=True):
        name, digest, mode, *values = row
        sent, free, rss, vm, elapsed = map(int, values)
        require((name, mode, sent) == key and digest == pins[name], "stage or binary")
        require(free == (credit.CAPACITY if sent == MODES[mode] else credit.CAPACITY - MODES[mode]), "lost credit")
        require(0 < rss <= vm and elapsed > 0, "sample")
        if report and sent in (0, 65536, 65537, 131072, 258047, MODES[mode] - 1, MODES[mode]):
            print(name, mode, sent, rss, vm, elapsed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", nargs=4, type=Path)
    parser.add_argument("--acked", action="store_true", help="repeat only the 1 MiB body with the client queue drained")
    args = parser.parse_args()
    if args.capture:
        capture(args.capture, acked=args.acked)
    else:
        with (HERE / ("acked.csv" if args.acked else "paused.csv")).open() as stream:
            rows = csv.reader(stream)
            equal(tuple(next(rows)), FIELDS, "header")
            verify(rows, archive_pins(), report=True, acked=args.acked)
