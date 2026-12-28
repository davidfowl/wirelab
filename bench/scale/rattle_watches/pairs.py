"""Compare interleaved launches within each round, refusing partial groups."""
from pathlib import Path
from statistics import median

from .trial import WATCHES, metrics, read, require

HERE = Path(__file__).parent


def ratios(groups, size, arm, control):
    samples = []
    for left, right in zip(groups[size, arm], groups[size, control], strict=True):
        require(left["round"] == right["round"], "round")
        require(left["status"] == right["status"] == "ok", "incomplete")
        a, b = metrics(left), metrics(right)
        samples.append(tuple(a[i] / b[i] for i in (0, 1, 4, 6)))
    require(len(samples) == 6, "missing block")
    return sum(row[0] > 1 for row in samples), *(median(col) for col in zip(*samples))


if __name__ == "__main__":
    print("file clients arm control wins rate CPU exchange end-PSS")
    for name in ("guarded", "reverse", "oldest", "balance", "retain", "release"):
        with (HERE / (name + ".jsonl")).open() as stream:
            variant = name if name in ("oldest", "balance", "retain", "release") else "sibling"
            groups = read(stream, reverse=name == "reverse", variant=variant)
        for size in (100, 1000):
            for arm in WATCHES:
                for control in ("stock", "Hyper"):
                    if arm != control:
                        wins, *values = ratios(groups, size, arm, control)
                        print(name, size, arm, control, wins, *(round(x, 4) for x in values))
