"""Compare return-time report consumption with the original batch build."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import floating_trial as trial

PIN = "64447190734b5908d5eb72a4f62b846cc940ec9e55b45d7286288ba7a5885bca"
PINS = dict(trial.PINS, floating=PIN)
identity = trial.identity


def roles(n, variant, shape):
    row = identity(n, variant, shape)
    if variant != "Hyper":
        row.update(workers=[2]*4, helpers=0, variant="return" if variant == "floating" else "batch")
    return row


def run(path, reverse=False, capture=None):
    print("fixed = batch, floating = return")
    steps = trial.plan(reverse)
    with patch.multiple(trial, PINS=PINS, identity=roles):
        if capture:
            from . import snapshot
            with patch.object(trial.demand, "trial", snapshot.trial):
                trial.capture(path, steps, *(x.resolve() for x in capture))
        return trial.compare(trial.read(path.read_text().splitlines(), steps))


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--capture", type=Path, nargs=4, metavar=("BATCH", "RETURN", "DRIVER", "HYPER"))
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--pair", type=Path)
    args = p.parse_args()
    if args.pair and (args.capture or args.reverse):
        p.error("pair requires two archived orders")
    passed = run(args.file, args.reverse, args.capture)
    if args.pair:
        passed &= run(args.pair, True)
    raise SystemExit(int(not passed))
