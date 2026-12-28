"""Build Blood's public server adapters against the refill watcher in a fresh directory."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window import preimage
from ..build import ROOT, patch

TARGETS = {"examples/blood": "hello", "comparison/boundary/blood": "store",
           "tests/library/blood": "checks"}


def prepare(dest):
    dest.mkdir()
    preimage.archive(dest, "*.blood", "tools/netns.py", "bench/library.py",
                     "tests/*.py", "comparison/boundary/*.py", "conformance")
    room = dest / "src/blood/room.blood"
    # Keep the unpatched source inside this disposable tree. The earlier
    # timing controls still have to run on the same baseline.
    baseline = dest / Path(__file__).relative_to(ROOT).with_name("room.original")
    baseline.write_text(preimage.source(preimage.ROOM))
    room.write_text(patch(baseline.read_text(), wide=True))
    print("refill room.blood", sha256(room.read_bytes()).hexdigest(), flush=True)


def build(dest, only_example):
    prepare(dest)
    with TemporaryDirectory() as db:
        for location, name in TARGETS.items():
            folder = dest / location
            for args in (["check"], ["lint"], ["build", "-o", name]):
                subprocess.run(["blood", "--db", db, *args], cwd=folder, check=True)
            print(name, sha256((folder / name).read_bytes()).hexdigest(), flush=True)
            if only_example:
                return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("--only-example", action="store_true")
    args = parser.parse_args()
    build(args.dest.resolve(), args.only_example)
