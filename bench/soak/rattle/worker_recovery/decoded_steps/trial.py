"""Bound final capacity at each decoded threshold and rerun the existing gates."""
from argparse import ArgumentParser
from functools import cache
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..chunk_stage import edges as previous
from ..report import require
from ..stage_owners.guard import trial

HERE = Path(__file__).parent
STEPS = tuple(k * 1024 for k in (256, 384, 640, 1152, 2176, 4096))
PINS = {"guard": trial.GUARD, "steps": "32ea477405b90938aee6cd5a1cf0407e244d38047a73ee3d063fa7be41dee19a"}
SIZES = (previous.PINS[0], "b9353a334e0df35faeb7ea1b2ef3d52ec43d0d6c40cc5db189ce7f94232fa45b")
HEADER = [*previous.HEADER[:-1], "steps"]
BASE = previous.cases


@cache
def cases():
    """Retain all earlier cuts and add completions and splits at every new step."""
    cuts = dict.fromkeys((n, cut) for _, n, cut, _ in BASE())
    sums = {n: checksum for _, n, _, checksum in BASE()}
    for step in STEPS:
        half = step // 2
        for n in (half - 1, half, half + 1):
            cuts[n, half // 2] = None
            cuts[previous.LIMIT, n] = None
            if n not in sums:
                sums[n] = previous.sizes.run.checksum(previous.sizes.DATA[:n])
    return tuple((kind, n, cut, sums[n]) for kind in (0, 1) for n, cut in cuts)


def target(n):
    return max((step for step in STEPS if step < 2 * n), default=0)


def check(rows):
    # Reuse both historical ceilings without requiring the rejected chunk targets.
    failures = previous.violations(rows)
    for arm, kind, n, cut, actual, ceiling in failures:
        print("steps" if arm == "chunk" else arm, kind, n, cut, actual, ">", ceiling)
    for kind, n, cut, _, guard, steps in rows:
        require(min(guard, steps) >= n, "undersized vector")
        if n <= 8:
            require(guard == steps == (8 if n else 0), "empty or tiny vector")
        if not kind and n >= previous.fixed.STAGE:
            require(guard == steps == n, f"fixed capacity at {n}, cut {cut}")
        if kind and target(n):
            require(steps == target(n), f"decoded step at {n}, cut {cut}")
    return failures


def capacities(path, builds=None):
    with patch.object(previous, "cases", cases), patch.object(previous, "HEADER", HEADER):
        if builds:
            probes = [builds / f"{arm}_sizes" for arm in PINS]
            previous.capture(probes, path)
        rows = previous.read(path, SIZES)
    failures = check(rows)
    args = [f"{kind},{n},{cap}" for kind, n, _, _, _, cap in rows]
    out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE/"Steps.lean",
                                   *args], text=True)
    expected = [f"{target(n) if k else 0} {str(cap > (max(8, 2*n-1) if n else 0)).lower()}"
                for k, n, _, _, _, cap in rows]
    require(out.splitlines() == expected, "Lean disagrees with sampled capacities")
    print(len(rows), "paired completions,", len(failures), "capacity misses")
    return int(bool(failures))


def compare(folder, builds=None, *, reverse=False, short=False):
    arms = tuple(PINS)
    paths = {arm: builds.resolve() / arm for arm in arms} if builds else None
    with patch.object(trial, "ARMS", arms), patch.object(trial, "ORDER", arms + arms[::-1]):
        if short:
            return trial.short(folder, paths, PINS)
        return trial.bursts(folder, paths, PINS, reverse)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--builds", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capacities", action="store_true")
    mode.add_argument("--reverse", action="store_true")
    mode.add_argument("--short", action="store_true")
    args = parser.parse_args()
    if args.capacities:
        raise SystemExit(capacities(args.path, args.builds))
    raise SystemExit(compare(args.path, args.builds, reverse=args.reverse, short=args.short))
