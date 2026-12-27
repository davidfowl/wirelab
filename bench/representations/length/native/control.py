"""Compare the same listener to itself and to the scalar reader in short bursts."""
import argparse
from pathlib import Path

from bench.representations.gains import control
from bench.representations.length import padded
from bench.representations.length.report import timing
from bench.representations.specialize.run import run, workload

CASES = ("fixed", "padded", "echo", "mixed")


def configure():
    padded.padded()
    run.CASES["padded"] = run.CASES["fixed"]
    run.FIXED_PATHS["padded"] = run.FIXED_PATHS["fixed"]
    workload()  # Restore the ordinary three-byte spelling on /echo.
    control.CASES_TO_TIME = CASES  # Four rotating cases. Keep the existing eight-way mix.


def replay(root):
    signatures = {}
    for name in ("identical", "interleaved"):
        timing(root / (name + ".csv"), "native", list(CASES), 4096, signatures)
    assert signatures["native", "padded"] == signatures["native", "fixed"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=("identical", "interleaved", "replay"))
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    if args.mode == "replay":
        replay(args.root.resolve())
    else:
        configure()
        control.compare(args.root, "native", args.mode == "identical")
