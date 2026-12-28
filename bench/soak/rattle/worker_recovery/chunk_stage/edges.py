"""#257. Compare completed body capacities without relaxing the growth ceiling."""
from argparse import ArgumentParser
from collections import Counter
import csv
from functools import cache
from pathlib import Path

from ..buffer_trial import edges as fixed
from ..last_growth import sizes
from ..report import require

FIRST, FINAL, STAGE = 24 << 10, 320 << 10, 384 << 10
LIMIT = 4 << 20
HEADER = ["chunked", "length", "cut", "checksum", "guard", "chunk"]
RECORDED = Path(__file__).with_name("edges.csv")
PINS = (
    "b44bae77309f4b1afbeadba367306cd6e8f04191686643c2fdab34b4a5522f76",
    "7f58ab8c4ce6d0069ef235457b2b0f447180003f4b0a8b1057b26c5a669a76a8",
)


@cache
def cases():
    # Retain both older matrices. Split at each trigger as well as completing
    # there. An independent /free reply separates writes, not kernel reads.
    require(sizes.LIMIT == LIMIT and fixed.STAGE == FINAL, "changed allocation plan")
    cuts = {}
    sums = {}
    for kind, n, cut, checksum in (*sizes.cases(), *fixed.cases()):
        cuts[n, cut] = None
        sums[n] = checksum
    # Include both points where an exact reservation crosses 2*n - 1.
    for edge in (FIRST, FINAL, STAGE, STAGE // 2, LIMIT // 2):
        for delta in (-1, 0, 1):
            n = edge + delta
            cuts[n, edge // 2] = None
            cuts[LIMIT, n] = None
            if n not in sums:
                sums[n] = sizes.run.checksum(sizes.DATA[:n])
    return tuple((kind, n, cut, sums[n]) for kind in (0, 1) for n, cut in cuts)


def capture(arms, path):
    def pins():
        return tuple(sizes.credit.pins("Rattle", arm)[0] for arm in arms)

    plan = cases()
    before = pins()
    require(len(set(before)) == 2, "identical diagnostics")
    guard, chunk = (sizes.collect(arm, plan) for arm in arms)
    # Preserve the full observations even when a capacity check fails.
    with path.open("x", newline="") as stream:
        out = csv.writer(stream, lineterminator="\n")
        out.writerow(["sha256", *before])
        out.writerow(HEADER)
        for case, a, b in zip(plan, guard, chunk, strict=True):
            out.writerow([*case, a, b])
    require(before == pins(), "publication changed")


def read(path, pins=None):
    with path.open(newline="") as stream:
        reader = csv.reader(stream)
        label, *digests = next(reader, [])
        require(label == "sha256" and len(digests) == len(set(digests)) == 2 and
                all(len(x) == 64 and bytes.fromhex(x).hex() == x for x in digests), "bad hashes")
        require(tuple(digests) == (PINS if pins is None else tuple(pins)), "wrong diagnostics")
        require(next(reader, None) == HEADER, "capacity schema")
        rows = [tuple(map(int, row)) for row in reader]
    for row, case in zip(rows, cases(), strict=True):
        require(len(row) == 6 and row[:4] == case, "unexpected upload")
    return rows


def targets(rows):
    for kind, n, cut, _, guard, chunk in rows:
        require(min(guard, chunk) >= n, "undersized vector")
        if n <= 8:
            require(guard == chunk == (8 if n else 0), "empty or tiny vector")
        if not kind and n >= fixed.STAGE:
            require(guard == chunk == n, f"fixed capacity at {n}, cut {cut}")
        if kind and n >= FIRST:
            expected = STAGE if n < FINAL else LIMIT
            require(chunk == expected, f"chunk capacity at {n}, cut {cut}")


def checked(path=RECORDED, pins=None):
    """Ordered integer rows for proof replay. Check violations separately."""
    rows = read(path, pins)
    targets(rows)
    return rows


def violations(rows):
    failures = []
    for kind, n, cut, _, guard, chunk in rows:
        ceiling = max(8, 2 * n - 1) if n else 0
        for name, actual in (("guard", guard), ("chunk", chunk)):
            if actual > ceiling:
                failures.append((name, kind, n, cut, actual, ceiling))
    return failures


def replay(path):
    rows = read(path)
    failures = violations(rows)
    counts = Counter(item[0] for item in failures)
    for arm, kind, n, cut, capacity, ceiling in failures:
        print(arm, "chunked" if kind else "fixed", n, "cut", cut, capacity, ">", ceiling)
    print(len(rows), "paired completions, historical ceiling exceeded on",
          "guard", counts["guard"], "chunk", counts["chunk"])
    targets(rows)
    return int(bool(failures))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--builds", nargs=2, metavar=("GUARD_SIZES", "CHUNK_SIZES"), type=Path)
    parser.add_argument("file", type=Path, nargs="?", default=RECORDED)
    args = parser.parse_args()
    if args.builds:
        capture(args.builds, args.file)
    raise SystemExit(replay(args.file))
