"""Use the five-position floating trial with two floating helper variants."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import floating_trial as trial

PIN = "a20c6a59841e35d3950f44aabe9261ab2d5ff1eeabf0dfe75287cdaaf085b8ae"
# Preserve the earlier ballot, slot positions, mandatory peers and gate.
# In-memory keys are roles in the earlier runner. Store actual variants.
PINS = dict(trial.PINS, fixed=trial.PINS["floating"], floating=PIN)
identity = trial.identity


def roles(n, variant, shape):
    row = identity(n, variant, shape)
    if variant != "Hyper":
        row.update(workers=[1]*4, helpers=4, variant="pair" if variant == "floating" else "single")
    return row


def run(path, reverse=False, capture=None):
    print("fixed = single pop, floating = paired pop")
    steps = trial.plan(reverse)
    with patch.multiple(trial, PINS=PINS, identity=roles):
        if capture:
            trial.capture(path, steps, *(x.resolve() for x in capture))
        groups = trial.read(path.read_text().splitlines(), steps)
        return trial.compare(groups)


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--capture", type=Path, nargs=4, metavar=("SINGLE", "PAIRED", "DRIVER", "HYPER"))
    p.add_argument("--reverse", action="store_true")
    p.add_argument("--pair", type=Path)
    args = p.parse_args()
    if args.pair and (args.capture or args.reverse):
        p.error("pair requires two archived orders")
    passed = run(args.file, args.reverse, args.capture)
    if args.pair:
        passed &= run(args.pair, True)
    raise SystemExit(int(not passed))
