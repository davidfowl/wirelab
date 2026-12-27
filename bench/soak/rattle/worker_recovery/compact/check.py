"""Collect native boundary observations or replay two existing workload schedules."""
import argparse
from contextlib import ExitStack
import csv
from pathlib import Path
import socket
import subprocess
import sys
from unittest.mock import patch

from bench.soak import run
from conformance.run import HOST, TIMEOUT, child, equal
from ..report import require
from ..room import replay as room
from ..room.eight.refund.parked import capture as credit
from ..size_class import capacity, compare, paused

HERE = Path(__file__).parent
ARMS = ("refund", "compact")
LIMIT = run.LARGEST
STOPS = tuple(sorted((*paused.STOPS, 8193)))
STAGES = (16384, 32768, 65536, 131072, 258048, LIMIT)
LENGTHS = sorted({n for _, n in capacity.cases()} |
                 {n + delta for n in (8192, *STAGES[:-1]) for delta in (-1, 0, 1)})


def pins():
    result = dict(zip(ARMS, (HERE / "sha256").read_text().split(), strict=True))
    equal(result["refund"], paused.archive_pins()["refund"], "changed control")
    require(len(set(result.values())) == 2, "same build")
    return result


def probe(exe, sums):
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
    cmd = [str(exe.resolve()), str(port), "1", str(LIMIT)]
    pipe = subprocess.PIPE
    with child(cmd, port, stdin=pipe, stdout=pipe) as proc, proc.stdin:
        # Four requests per probe. Keep each framing below the ordinary
        # 100-request connection limit without dropping a successor.
        values = []
        for mode in (0, 1):
            with ExitStack() as stack:
                peer = credit.connect(stack, port, proc)
                values.extend(capacity.prompt(peer, mode, n, sums[n]) for n in LENGTHS)
                peer[0].shutdown(socket.SHUT_WR)
                equal(peer[1].read(1), b"", "EOF")
        proc.stdin.close()
        equal(proc.wait(timeout=TIMEOUT), 0, "exit")
        equal(proc.stdout.read(), b"stopped\n", "drained")
    return values


def check_sizes(rows):
    cases = [(mode, n) for mode in (0, 1) for n in LENGTHS]
    for row, key in zip(rows, cases, strict=True):
        mode, n, control, new = map(int, row)
        equal((mode, n), key, "order")
        lower = max(8, n) if n else 0
        require(lower <= control <= LIMIT and lower <= new <= LIMIT, "capacity")
        if n <= 8192:
            require(new <= min(8192, max(8, 2*n - 1)) if n else new == 0, "tiny capacity")
        else:
            expected = next(stage for stage in STAGES if stage >= n) if mode else n
            require(new == expected, "stage mismatch")


def capture(paths, folder):
    hashes = [credit.pins("Rattle", path)[0] for path in paths]
    require(len(set(hashes)) == 2, "same binary")
    folder.mkdir()
    (folder / "sha256").write_text("".join(pin + "\n" for pin in hashes))
    sums = {n: run.checksum(capacity.sizes.DATA[:n]) for n in LENGTHS}
    values = [probe(path, sums) for path in paths]
    cases = [(mode, n) for mode in (0, 1) for n in LENGTHS]
    rows = [(*key, a, b) for key, a, b in zip(cases, *values, strict=True)]
    with (folder / "sizes.csv").open("x") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("chunked", "length", *ARMS))
        writer.writerows(rows)
    check_sizes(rows)
    data = {n: capacity.sizes.DATA[:n] for n in set(paused.MODES.values())}
    results = {n: b"%d %d" % (n, run.checksum(body)) for n, body in data.items()}
    # Add the first fixed jump without dropping a stop from the old sequence.
    with patch.object(paused, "STOPS", STOPS), (folder / "partial.csv").open("x") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(paused.FIELDS)
        for arm, path, pin in zip(ARMS, paths, hashes, strict=True):
            for mode, n in paused.MODES.items():
                for row in paused.trial(path, mode, data[n], results[n], acked=True):
                    writer.writerow((arm, pin, mode, *row))
            equal(credit.pins("Rattle", path), [pin], "changed binary")


def verify_partial(rows, hashes):
    with patch.object(paused, "STOPS", STOPS):
        expected = [(a, m, n) for a in ARMS for m in paused.MODES for n in paused.stops(m)]
    for row, key in zip(rows, expected, strict=True):
        arm, digest, mode, *fields = row
        n, free, rss, vm, elapsed = map(int, fields)
        require((arm, mode, n) == key and digest == hashes[arm], "stage or pin")
        remaining = paused.MODES[mode] if n < paused.MODES[mode] else 0
        require(free == credit.CAPACITY - remaining, "partial credit")
        require(0 < rss <= vm and elapsed > 0, "memory or time")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--probe", nargs=2, type=Path)
    group.add_argument("--held", nargs=2, type=Path)
    args = parser.parse_args()
    if args.probe:
        require(args.folder is not None, "fresh folder")
        capture(args.probe, args.folder)
    elif args.held:
        require(args.folder is not None, "fresh folder")
        sys.exit(compare.record(args.folder, dict(zip(ARMS, args.held, strict=True)), ARMS))
    else:
        require(args.folder is None, "replay only the pinned archive")
        hashes = pins()
        compare.summary(list(compare.verify(HERE / "held", hashes, ARMS)), ARMS)
        for r in room.verify(*room.data(HERE / "turnover"), *hashes.values(), eight=True):
            print(*(r[k] for k in ("start", "work", "build", "growth", "cold_miss",
                                   "quiet", "peak", "over_plan", "over64", "cpu_us", "p99_ms")))
