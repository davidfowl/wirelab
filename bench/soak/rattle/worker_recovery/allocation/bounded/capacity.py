"""Measure three native adapters, or replay their saved vector capacities."""
import argparse
import subprocess
from functools import cache
from pathlib import Path

from bench.soak import run
from ...report import read, require
from ..capacity import main as measure

BUILDS = ("baseline", "first", "bounded")
HALF = run.LARGEST // 2
# Two framings and one successor per upload, then /free. Keep all 81
# requests on a single connection per adapter (100 requests maximum).
SIZES = (0, 1, 7, 8, 9, 15, 16, 17, 8191, 8192, 8193, 39_999, 40_000, 40_001,
         65_536, HALF - 1, HALF, HALF + 1, run.LARGEST - 1, run.LARGEST)


# Four requests per size (two framings plus markers) and a final credit
# query, all within the server's 100-request limit.
PREFIXES = (*range(18), 31, 32, 33, 63, 64, 65)


@cache
def expected():
    lean = Path(__file__).with_name("Growth.lean")
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", lean], text=True)
    values = {}
    for line in output.splitlines():
        if line.startswith("prefix "):
            _, size, capacity = line.split()
            require(int(size) == len(values), "missing Lean prefix")
            values[int(size)] = int(capacity)
    require(len(values) == max(PREFIXES) + 1, "incomplete Lean output")
    return values


@cache
def checksums():
    # Independently reconstruct the fixture 1, 2, ..., 250, 0, 1, ...
    # Extend one prefix at a time instead of repeating the large uploads.
    result = {}
    previous = total = 0
    for size in sorted(set(SIZES) | set(PREFIXES)):
        for position in range(previous + 1, size + 1):
            total = (31 * total + position % 251) & 0xffffffff
        result[size] = total
        previous = size
    return result


def check_bounded(work, size, capacity):
    # Check the final observation for any segmentation. When growth occurs,
    # the old capacity is strictly less than the new decoded length. The
    # last doubled target is thus at most 2 * (size - 1), capped by the grant.
    if work == "fixed" or size == 0:
        low = high = size
    else:
        low = max(8, size)
        high = min(run.LARGEST, max(8, 2 * (size - 1)))
    require(capacity >= low, f"{work} {size} below the minimum target {low}")
    # reserve_exact can return more than requested. A larger reading breaks
    # the model assumption without identifying the allocator as the cause.
    require(capacity <= high, f"{work} {size} capacity {capacity} exceeds exact-capacity "
            f"bound {high}. Check allocator rounding and the growth rule")


def check_capacity(rows, timed, *, sizes=SIZES):
    """Check the diagnostic table against the separate timed binary digests."""
    expected = ((build, size, work) for build in BUILDS
                for size in sizes for work in ("fixed", "chunks"))
    hashes = {}
    for row, identity in zip(rows, expected, strict=True):
        build, size, work = identity
        require((row["build"], row["size"], row["work"]) == identity, "capacity order")
        digest = row["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "adapter digest")
        require(digest not in timed, "timed binary used as diagnostic")
        require(hashes.setdefault(build, digest) == digest, "adapter changed")
        charge = size if work == "fixed" else run.LARGEST
        require((row["charge"], row["checksum"]) == (charge, checksums()[size]), "upload identity")
        capacity = row["capacity"]
        require(capacity >= size, "body exceeds capacity")
        if build == "first":
            require(capacity >= charge if size else capacity == 0, "first-slice capacity")
        elif build == "bounded":
            check_bounded(work, size, capacity)
    require(len(set(hashes.values())) == len(BUILDS), "same adapter")
    return hashes


def check_prefixes(rows, timed, adapters):
    rows = list(rows)  # Validate and then compare every prefix, even from a CSV iterator.
    require(check_capacity(rows, timed, sizes=PREFIXES) == adapters, "different diagnostic binary")
    for row in rows:
        if row["work"] == "chunks" and row["build"] == "bounded":
            require(row["capacity"] == expected()[row["size"]], "Lean prefix differs")


def timed_digests(attempts):
    hashes = {}
    for row in attempts:
        build, digest = row["build"], row["sha256"]
        require(len(digest) == 64 and bytes.fromhex(digest).hex() == digest, "timed digest")
        require(hashes.setdefault(build, digest) == digest, "timed binary changed")
    require(hashes.keys() == set(BUILDS) and len(set(hashes.values())) == len(BUILDS),
            "missing timed comparison")
    return hashes


def replay(folder):
    timed = timed_digests(read(folder, "attempts.csv"))
    require(timed == timed_digests(read(folder / "extra", "attempts.csv")), "timed builds differ")
    digests = set(timed.values())
    adapters = check_capacity(read(folder, "capacity.csv"), digests)
    check_prefixes(read(folder, "prefixes.csv"), digests, adapters)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binaries", type=Path, nargs="*", metavar="BINARY",
                        help="baseline, first and bounded diagnostic adapters. Write CSV to stdout")
    parser.add_argument("--check", type=Path, metavar="FOLDER",
                        help="replay capacity.csv against timed attempts.csv files under FOLDER")
    parser.add_argument("--prefixes", action="store_true", help="force one decoded byte per chunk")
    args = parser.parse_args()
    if args.check and not args.binaries and not args.prefixes:
        replay(args.check)
        print(f"Checked {len(BUILDS)} diagnostic adapters across {len(SIZES)} sizes and {len(PREFIXES)} prefixes")
    elif not args.check and len(args.binaries) == len(BUILDS):
        if args.prefixes:
            measure(*args.binaries, sizes=PREFIXES, chunk_size=1)
        else:
            measure(*args.binaries, sizes=SIZES)
    else:
        parser.error("provide three binaries or --check FOLDER")
