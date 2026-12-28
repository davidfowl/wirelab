import argparse
from pathlib import Path

from . import controls, fast
from .record import collect
from .report import build

parser = argparse.ArgumentParser(description="Rebuild the soak dashboard from saved attempts.")
parser.add_argument("history", type=Path)
parser.add_argument("--collect", action="store_true", help="Import completed GitHub runs first.")
args = parser.parse_args()
if args.collect:
    collect(args.history / "runs")
    fast.collect(args.history / "checks")
    controls.collect(args.history / "controls")
print(build(args.history))
