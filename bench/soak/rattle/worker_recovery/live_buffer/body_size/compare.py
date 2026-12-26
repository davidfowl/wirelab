"""Change only the declared body size in the fixed-count turnover probe."""
import argparse
from contextlib import ExitStack
from pathlib import Path

from bench.soak import run
from ...report import read, require
from ...turnover.measure import payloads
from ..capture import ORDER, SLOTS, series
from ..replay import summarize

SIZES = {"small": 4 << 10, "large": 4 << 20}
HERE = Path(__file__).parent


def plan():
    for start in range(len(ORDER)):
        for label in reversed(SIZES) if start % 2 else SIZES:
            yield label, start


def capture(folder, binary, expected):
    folder.mkdir()
    failed = False
    with ExitStack() as files:
        runs = {}
        for label, size in SIZES.items():
            payloads(size)
            digest, runs[label] = series(binary, folder / label, files, size=size)
            require(digest == expected, "wrong native build")
        for label, start in plan():
            failed |= runs[label](start)
    return int(failed)


def compare(folder, expected):
    results, intervals = {}, {}
    for label, size in SIZES.items():
        path = folder / label
        rows, probes = summarize(path, size=size)
        require(next(read(path, "attempts.csv"))["sha256"] == expected, "wrong native build")
        require(all(p["capacity"] == SLOTS * size for p in probes if p["live"]),
                "wrong reservation")
        uploads = list(read(path, "uploads.csv"))
        waves = list(read(path, "waves.csv"))
        samples = list(read(path, "samples.csv"))
        for start, row in enumerate(rows):
            intervals[label, start] = (
                min(u["connect"] for u in uploads if u["start"] == start),
                max(w["finish"] for w in waves if w["start"] == start))
            quiet = [s["quiet_kib"] for s in samples if s["start"] == start]
            row.update(first=quiet[0], increase=max(quiet[1:]) - quiet[0])
            results[label, start] = row
    previous = 0
    for key in plan():
        begin, finish = intervals[key]
        require(previous < begin < finish, "wrong traffic order")
        previous = finish
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--sha256", default=(HERE / "sha256").read_text().strip())
    args = parser.parse_args()
    status = capture(args.folder, args.capture, args.sha256) if args.capture else 0
    results = compare(args.folder, args.sha256)
    print("start release size first KiB increase KiB growth % high KiB misses over CPU us dispatch ms p99 ms")
    for label, start in plan():
        row = results[label, start]
        print(start, ORDER[start], label, row["first"], row["increase"], row["growth"],
              row["high"], row["misses"], row["over"], round(row["server_us"], 1),
              round(row["dispatch_ms"], 2), row["p99_ms"])
    raise SystemExit(status)
