"""Repeat only the ordinary arm after #291 changed request ownership."""
import argparse
from pathlib import Path

from bench.soak import run
from .measure import HERE, SLOTS, WAVES, payloads, require, series
from .replay import data, verify_series

ORDER = (("fixed", "baseline"), ("chunks", "baseline"))


def verify(folder, pin, reverse=False):
    rows, _ = verify_series(*data(folder), {"baseline": pin}, ORDER, reverse)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--capture", type=Path, help="native ordinary soak binary")
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--sha256", help="expected executable hash for a separate build")
    args = parser.parse_args()
    pin = args.sha256 or (HERE / "listener.sha256").read_text().strip()
    status = 0
    if args.capture:
        require(run.WORKERS == 64 and SLOTS == 8 and WAVES == 3, "changed workload")
        payloads()
        payloads(1)
        status = series(args.folder, {"baseline": [str(args.capture.resolve())]}, ORDER, args.reverse)
    for result in verify(args.folder, pin, args.reverse):
        print(*(f"{k}={result[k]}" for k in ("work", "served", "first_kib", "quiet", "growth",
                                             "peak", "ceiling_kib", "cold_miss", "over_plan", "over64",
                                             "cpu_us", "p99_ms", "driver_ns", "queued_ns")))
    raise SystemExit(status)
