"""Compare interleaved launches within each round, refusing partial groups."""
from pathlib import Path
from statistics import median

from .trial import WATCHES, metrics, read, require

HERE = Path(__file__).parent


def samples_for(groups, size, arm, control):
    samples = []
    for left, right in zip(groups[size, arm], groups[size, control], strict=True):
        require(left["round"] == right["round"], "round")
        require(left["status"] == right["status"] == "ok", "incomplete")
        a, b = metrics(left), metrics(right)
        samples.append(tuple(a[i] / b[i] for i in (0, 1, 4, 6)))
    require(len(samples) == 6, "missing block")
    return samples


def ratios(groups, size, arm, control, *, reverse=None):
    samples = samples_for(groups, size, arm, control)
    if reverse is not None:
        for block, order in [(groups, range(1, 7)), (reverse, range(6, 0, -1))]:
            require([r["round"] for r in block[size, arm]] == list(order), "block order")
        samples.extend(samples_for(reverse, size, arm, control))
    return sum(row[0] > 1 for row in samples), *(median(col) for col in zip(*samples))


def show(name, groups, reverse=None):
    for size in (100, 1000):
        for arm in WATCHES:
            for control in ("stock", "Hyper"):
                if arm != control:
                    wins, *values = ratios(groups, size, arm, control, reverse=reverse)
                    print(name, size, arm, control, wins, *(round(x, 4) for x in values))


if __name__ == "__main__":
    print("file clients arm control wins rate CPU exchange end-PSS")
    for name in ("guarded", "reverse", "oldest", "balance", "retain"):
        with (HERE / (name + ".jsonl")).open() as stream:
            variant = "sibling" if name in ("guarded", "reverse") else name
            show(name, read(stream, reverse=name == "reverse", variant=variant))
    with (HERE / "release.jsonl").open() as stream:
        forward = read(stream, variant="release")
    with (HERE / "release-reverse.jsonl").open() as stream:
        backward = read(stream, reverse=True, variant="release")
    show("release", forward)
    show("release-reverse", backward)
    show("release-both", forward, backward)
