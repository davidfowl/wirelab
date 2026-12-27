"""Compare the same equal-work plan on shipping before and after #297."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..equal_mix import replay as checks
from ..report import require
from .capture import HERE, equal, identify, pins

BUILDS = ("shipping", "current")


def manifest():
    old = pins()
    current = (HERE / "current.sha256").read_text().strip()
    require(len(current) == 64 and bytes.fromhex(current).hex() == current
            and current not in old.values(), "need a distinct native build")
    return dict(shipping=old["shipping"], current=current, launch=old["launch"])


def capture(root, dest, reverse):
    hashes = manifest()
    identify(root, hashes)
    with (patch.object(equal, "ARMS", BUILDS), patch.object(equal, "PINS", hashes),
          patch.object(equal.prior, "ARMS", BUILDS), patch.object(equal.prior, "PINS", hashes)):
        result = equal.capture(root, dest, reverse)
    identify(root, hashes)
    return result


def verify(root):
    with patch.object(checks, "ARMS", BUILDS), patch.object(checks, "PINS", manifest()):
        return checks.verify(root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path, nargs="?", default=HERE / "shipping")
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        raise SystemExit(capture(args.capture.resolve(), args.dest, args.reverse))
    if args.reverse:
        parser.error("replay always checks both orders")
    rows = verify(args.dest)
    for row in rows:
        print(row["series"], row["build"], row["quiet_series"], row["high"], row["ceiling"],
              row["active_us"], row["active_rate"], row["driver_ns"], row["queued_ns"],
              row["p99_ms"], row["slowest"], row["misses"], row["over"])
    failures = sum(map(checks.prior.failed, rows))
    print(failures, "of", len(rows), "shipping starts missed")
    raise SystemExit(int(failures > 0))
