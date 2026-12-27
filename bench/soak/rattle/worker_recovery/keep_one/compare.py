"""Balance the original, idle and guarded pools across all six permutations."""
import argparse
from pathlib import Path
from statistics import median

from .. import pairs
from ..idle_return.compare import PINS as CONTROLS

HERE = Path(__file__).parent
ARMS = ("ordinary", "idle", "guard")
PINS = {**CONTROLS, "guard": "6a446eeca2072243c6242bbd657f3060eb4a3807a1cc9cd1d156274a36b611af"}


def schedule(arms=ARMS):
    # Rotate both directions. Each position sees each arm once per framing order.
    for chunks_first in (False, True):
        order = arms[::-1] if chunks_first else arms
        for n in range(len(order)):
            block = 1 + n + len(order) * int(chunks_first)
            for arm in order[n:] + order[:n]:
                yield block, arm, chunks_first


def verify(folder):
    expected = PINS if folder.resolve() == (HERE / "runs").resolve() else None
    return pairs.verify(folder, ARMS, expected, schedule)


def summary(rows):
    # Match by block and framing, even when the frame order reverses.
    paired = {arm: {(r["pair"], r["work"]): r for r in rows if r["arm"] == arm} for arm in ARMS}
    for arm, group in paired.items():
        def middle(key):
            return median(r[key] for r in group.values())

        def total(key):
            return sum(r[key] for r in group.values())

        yield (f"| {arm} | {middle('quiet'):,.0f} | {middle('peak'):,.0f} | "
               f"{total('cold_miss')} | {total('over_plan')} | {total('over64')} | "
               f"{middle('cpu_us'):,.0f} | {middle('p99_ms'):.2f} | "
               f"{max(r['slowest_ms'] for r in group.values()):.2f} | "
               f"{middle('driver_ns') / 1e6:.1f} | {middle('queued_ns') / 1e6:.1f} |")
    for control in ("ordinary", "idle"):
        for key in ("quiet", "peak", "cpu_us", "p99_ms"):
            changes = [r[key] - paired[control][k][key] for k, r in paired["guard"].items()]
            yield (f"guard vs {control} {key} lower={sum(v < 0 for v in changes)} "
                   f"tied={changes.count(0)} higher={sum(v > 0 for v in changes)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE / "runs")
    parser.add_argument("--capture", nargs=3, type=Path, metavar=("ORDINARY", "IDLE", "GUARD"))
    parser.add_argument("--summary", action="store_true", help="Show medians and paired directions")
    args = parser.parse_args()
    status = 0
    if args.capture:
        binaries = dict(zip(ARMS, args.capture, strict=True))
        status = pairs.capture(args.folder, binaries, ARMS, schedule)
    rows = list(verify(args.folder))
    if args.summary:
        print(*summary(rows), sep="\n")
    else:
        for row in rows:
            print(*(f"{k}={v}" for k, v in row.items()))
    raise SystemExit(status)
