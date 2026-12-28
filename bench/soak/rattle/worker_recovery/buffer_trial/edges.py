"""Check native capacities, exact sums, held credit and pipelined successors."""
from argparse import ArgumentParser
import csv
from pathlib import Path

from ..last_growth import sizes
from ..report import require

HERE = Path(__file__).parent
FIRST = 20 << 10
FINAL = 256 << 10
STAGE = 320 << 10
LIMIT = 4 << 20
HEADER = ["chunked", "length", "cut", "checksum", "baseline", "stage"]


def cases():
    # Sweep both completed body sizes and incomplete prefixes. A split
    # requires an independent credit reply before sending the remaining bytes.
    cuts = [(0, 0), (1, 0), (300000, 16384)]
    for edge in (FIRST, FINAL, STAGE):
        for delta in (-1, 0, 1):
            cuts.extend(((edge + delta, edge // 2), (LIMIT, edge + delta)))
    cuts.extend(((LIMIT - 1, FINAL), (LIMIT, 0)))
    sums = {n: sizes.run.checksum(sizes.DATA[:n]) for n in dict(cuts)}
    return [(kind, n, cut, sums[n]) for kind in (0, 1) for n, cut in cuts]


def verify(rows, plan):
    for row, case in zip(rows, plan, strict=True):
        kind, n, cut, checksum, ordinary, staged = map(int, row)
        require((kind, n, cut, checksum) == case, "unexpected body")
        ceiling = max(8, 2 * n - 1) if n else 0
        require(n <= ordinary <= ceiling and n <= staged <= ceiling, "capacity")
        if not kind and n >= STAGE:
            require(staged == n, "spare fixed capacity")


def capture(arms, output):
    plan = cases()
    pins = [sizes.credit.pins("Rattle", app)[0] for app in arms]
    require(len(set(pins)) == 2, "identical diagnostics")
    columns = [sizes.collect(app, plan) for app in arms]
    require([sizes.credit.pins("Rattle", app)[0] for app in arms] == pins, "publication changed")
    rows = [(*case, a, b) for case, a, b in zip(plan, *columns, strict=True)]
    with output.open("x") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["sha256", *pins])
        writer.writerow(HEADER)
        writer.writerows(rows)
    verify(rows, plan)


def replay(path):
    with path.open() as stream:
        reader = csv.reader(stream)
        label, baseline, staged = next(reader)
        require(label == "sha256" and baseline != staged and
                all(len(bytes.fromhex(pin)) == 32 for pin in (baseline, staged)), "digest")
        require(next(reader) == HEADER, "capacity schema")
        rows = list(reader)
        verify(rows, cases())
        return rows


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?", default=HERE / "edges.csv")
    parser.add_argument("--builds", type=Path, nargs=2)
    args = parser.parse_args()
    if args.builds:
        capture(args.builds, args.file)
    print(len(replay(args.file)), "matched body capacity checks")
