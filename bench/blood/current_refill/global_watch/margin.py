"""Replay both traffic shapes and sizes for the same four-watch binary."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import median

from . import floating_trial as hot, scale
from ..gates import require


def paired(runs, hyper):
    n = len(hyper)
    require(n in (3, 5) and set(runs) == set(hyper) == set(range(1, n + 1)), "rounds")
    rate = median(x[0] for x in runs.values())
    reference = median(x[0] for x in hyper.values())
    wins = sum(runs[i][0] > hyper[i][0] for i in runs)
    ratios = [median(runs[i][j] / hyper[i][j] for i in runs) for j in range(8)]
    # For an odd number of rounds, multiplying every rate by more
    # than this factor would cross both strict throughput tests.
    boundary = max(reference / rate, median(hyper[i][0] / runs[i][0] for i in runs))
    return rate > reference and 2 * wins > n, wins, boundary, ratios


def check(active, skew):
    missed, winners = scale.compare(active, scale.NORMAL)
    hot_pass = hot.compare(skew)
    pairs = [(str(size), active[cpu, size, "four"], active[cpu, size, "Hyper"])
             for cpu, size in scale.NORMAL]
    pairs.extend((shape, skew["floating", shape], skew["Hyper", "single"]) for shape in ("single", "spread"))
    passed = not missed and "four" in winners and hot_pass
    print("shape wins boundary rate CPU/GET cores dispatch99 exchange99 release99 peak_PSS end_PSS")
    for label, runs, hyper in pairs:
        won, count, boundary, ratios = paired(runs, hyper)
        print(label, f"{count}/{len(runs)}", f"{boundary:.5f}", *(f"{x:.4f}" for x in ratios))
        passed &= won
    return passed


def replay(active, skew, reverse):
    # Both readers check every pin, schedule and completion record.
    # scale.replay also validates the observed partition bounds in Lean.
    require(scale.PINS["Hyper"] == hot.PINS["Hyper"], "different comparator")
    groups = scale.replay(active, scale.plan(reverse), hot.PINS["floating"])
    with skew.open() as stream:
        uneven = hot.read(stream, hot.plan(reverse))
    return check(groups, uneven)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    for name in ("active", "skew", "active_reverse", "skew_reverse"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    forward = replay(args.active, args.skew, False)
    reverse = replay(args.active_reverse, args.skew_reverse, True)
    print("four watches across both orders", forward and reverse)
    raise SystemExit(int(not (forward and reverse)))
