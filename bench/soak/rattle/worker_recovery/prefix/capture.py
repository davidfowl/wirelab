"""Exercise distinct active prefixes and idle reuse through a public listener."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import socket
import subprocess
from time import monotonic, sleep

from bench.soak import run
from conformance.run import HOST, TIMEOUT, child, equal, fields, line, read_exact, reply
from ..compact import check as compact
from ..report import require
from ..room.eight.refund.parked import capture as credit
from ..size_class import capacity, compare, paused

HERE = Path(__file__).parent
ARMS = ("zero", "two")
LIMIT = run.LARGEST
SIZES = (8193, 258048, 258049)
HEADER = ("arm", "workers", "wave", "event", "lane", "free",
          "slots", "taken", "hits", "given", "saved", "idle")


def snapshot(probe, taken, given):
    sock, reader = probe
    until = monotonic() + TIMEOUT
    # A credit GET can overtake an upload on a different socket. Bound
    # polling and stop before exhausting the connection's request count.
    for _ in range(6):
        sock.sendall(b"GET /cache HTTP/1.1\r\nHost: a\r\n\r\n")
        equal(line(reader)[:13], b"HTTP/1.1 200 ", "cache status")
        length, = fields(reader)[b"content-length"]
        require(length.isdigit() and 4 <= int(length) <= 60, "snapshot length")
        value = read_exact(reader, int(length))
        if value != b"busy":
            counts = tuple(map(int, value.split()))
            if len(counts) == 6 and (counts[1], counts[3]) == (taken, given):
                return counts
        require(monotonic() < until, "late counters")
        sleep(.01)
    raise ValueError(f"expected {taken} taken / {given} given, got {value!r}")


def expected(slots, wave):
    # Start with three grants and no releases. Finish in reverse order
    # in the second wave. The last lane crosses the stage by one byte.
    idle = slots if wave else 0
    takes = returns = 3 * wave
    hits = 0
    saved = idle
    for i in range(3):
        takes += 1
        hits += int(idle > 0)
        idle = max(0, idle - 1)
        yield "park", i, (2-i)*LIMIT, slots, takes, hits, returns, saved, idle
    for j, i in enumerate((0, 1, 2) if wave == 0 else (2, 1, 0)):
        returns += 1
        if idle < slots:
            idle += 1
            saved += 1
        if i == 2:
            yield "promote", i, j*LIMIT, slots, takes, hits, returns, saved, idle
        yield "finish", i, (j+1)*LIMIT, slots, takes, hits, returns, saved, idle


def sequence(binary, workers, arm, wave_data):
    slots = 0 if arm == "zero" else 2
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    cmd = [str(binary.resolve()), str(port), str(workers), str(3*LIMIT)]
    pipe = subprocess.PIPE
    with child(cmd, port, stdin=pipe, stdout=pipe) as proc, proc.stdin:
        for wave in (0, 1):
            with ExitStack() as stack:
                probe = credit.connect(stack, port, proc)
                peers = [credit.connect(stack, port, proc) for _ in SIZES]
                for event, lane, free, cap, taken, hits, given, saved, idle in expected(slots, wave):
                    peer = peers[lane]
                    sock, reader = peer
                    data, checksum = wave_data[wave, lane]
                    if event == "park":
                        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                        sock.sendall(credit.POST % b"Transfer-Encoding: chunked")
                        reply(reader, {"status": 100})
                        sock.sendall(b"%x\r\n" % len(data) + data[:8193])
                        paused.drain_client(sock)
                    elif event == "promote":
                        sock.sendall(data[8193:])
                        paused.drain_client(sock)
                    else:
                        rest = b"" if lane == 2 else data[8193:]
                        sock.sendall(rest + b"\r\n0\r\n\r\n")
                        reply(reader, {"status": 200, "length": len(checksum)}, checksum)
                    counts = snapshot(probe, taken, given)
                    equal(counts, (cap, taken, hits, given, saved, idle), "cache ledger")
                    actual = credit.available(peer if event == "finish" else probe)
                    equal(actual, free, "charged credit")
                    yield arm, workers, wave, event, lane, actual, *counts
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "drained")


def capture(folder, paths):
    pins = [credit.pins("Rattle", exe)[0] for exe in paths]
    require(len(set(pins)) == 2, "distinct native builds")
    folder.mkdir()
    (folder / "sha256").write_text("".join(p + "\n" for p in pins))
    pattern = capacity.sizes.DATA
    waves = {}
    for wave in (0, 1):
        for lane, n in enumerate(SIZES):
            offset = 1 + wave*3 + lane
            data = pattern[offset:offset+n]
            require(len(data) == n, "short prefix")
            waves[wave, lane] = data, b"%d %d" % (n, run.checksum(data))
    require(len({checksum for _, checksum in waves.values()}) == 6, "distinct payloads")
    with (folder / "prefix.csv").open("x") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(HEADER)
        for arm, path, pin in zip(ARMS, paths, pins, strict=True):
            for workers in (1, 4):
                writer.writerows(sequence(path, workers, arm, waves))
                equal(credit.pins("Rattle", path), [pin], "changed binary")
    sums = {n: run.checksum(pattern[:n]) for n in compact.LENGTHS}
    caps = [compact.probe(path, sums) for path in paths]
    cases = [(kind, n) for kind in (0, 1) for n in compact.LENGTHS]
    with (folder / "sizes.csv").open("x") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("chunked", "length", *ARMS))
        for (kind, n), a, b in zip(cases, *caps, strict=True):
            writer.writerow((kind, n, a, b))
    equal([credit.pins("Rattle", exe)[0] for exe in paths], pins, "changed binaries")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("zero", type=Path)
    parser.add_argument("two", type=Path)
    parser.add_argument("--held", action="store_true")
    args = parser.parse_args()
    if args.held:
        raise SystemExit(compare.record(args.folder, {"zero": args.zero, "two": args.two}, ARMS))
    capture(args.folder, (args.zero, args.two))
