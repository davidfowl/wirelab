"""Build the guarded listener in disposable Blood workspaces."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..eligibility.build import prior
from ..return_seat import build as seat

PIN = "9eb7bbdda0f8e744e64f89ca693f07e546209d46"
TARGETS = {"examples/blood": "hello", "comparison/boundary/blood": "store",
           "tests/library/blood": "checks", "src/blood": "wire"}


def prepare(root, delay):
    dest = seat.prepare(root, "refill", PIN)
    if delay:
        prior.instrument(dest, True, True)
        dest = dest.rename(root / "pair_delay_trace")
    else:
        files = subprocess.check_output(
            ["git", "archive", PIN, "tests/*.py", "comparison/*.py", "bench/*.py",
             "conformance", "tools/netns.py"], cwd=seat.ROOT)
        subprocess.run(["tar", "-xC", dest], input=files, check=True)
    return dest


def build(root, delay):
    dest = prepare(root, delay)
    targets = {"examples/blood": "probe"} if delay else TARGETS
    with TemporaryDirectory() as db:
        for location, name in targets.items():
            folder = dest / location
            for args in (["check"], ["lint"], ["build", "-o", name]):
                subprocess.run(["blood", "--db", db, *args], cwd=folder, check=True)
            print(name, sha256((folder / name).read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--delay", action="store_true")
    args = parser.parse_args()
    build(args.root.resolve(), args.delay)
