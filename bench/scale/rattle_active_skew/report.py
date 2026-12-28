"""Medians per order and ratios between launches within the same round."""
import argparse
from pathlib import Path
from statistics import median

from bench.scale.rattle_watches.trial import metrics, require
from .trial import ORDER, read


def paired(groups, left, right):
    ratios = []
    for i, block in enumerate(groups):
        expected = range(1, 9) if i == 0 else range(8, 0, -1)
        for n, a, b in zip(expected, block[left], block[right], strict=True):
            require(a["round"] == b["round"] == n, "block order")
            x, y = metrics(a), metrics(b)
            ratios.append([x[j]/y[j] for j in (0, 1, 3, 4, 6)])
    return (sum(r[0] > 1 for r in ratios), *(median(v) for v in zip(*ratios)))


def report(groups):
    print("order arm GET/s CPU-us dispatch-ms exchange-ms PSS-KiB")
    for order, block in enumerate(groups):
        for arm in ORDER:
            cols = [median(v) for v in zip(*map(metrics, block[arm]))]
            print(order, arm, *(round(cols[j], 3) for j in (0, 1, 3, 4, 6)))
    print("arm control wins rate CPU dispatch exchange PSS")
    for width in (2, 4, 8):
        left = f"single{width}"
        for right in (f"spread{width}", "single8", "stock", "Hyper"):
            if left != right:
                print(left, right, *(round(v, 4) for v in paired(groups, left, right)))
    for width in (2, 4, 8):
        left = f"spread{width}"
        for right in ("spread8", "stock", "Hyper"):
            if left != right:
                print(left, right, *(round(v, 4) for v in paired(groups, left, right)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("forward", type=Path)
    parser.add_argument("reverse", type=Path, nargs="?")
    args = parser.parse_args()
    with args.forward.open() as stream:
        blocks = [read(stream)]
    if args.reverse:
        with args.reverse.open() as stream:
            blocks.append(read(stream, reverse=True))
    report(blocks)
