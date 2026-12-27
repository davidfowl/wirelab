"""Build Blood's public server adapters against the refill watcher in a fresh directory."""
import argparse
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tests.server.admission.handover.window import preimage
from ..build import ROOT, patch

TARGETS = {"examples/blood": "hello", "comparison/boundary/blood": "store",
           "tests/library/blood": "checks"}


def prepare(dest):
    dest.mkdir()
    # Include all workspace members. Lint checks for exports that no program uses.
    workspace = ROOT / "workspace.blood"
    files = [workspace, ROOT / "tools/netns.py", ROOT / "bench/library.py"]
    for member in re.findall(r'"([^"]+)"', workspace.read_text()):
        files.extend((ROOT / member).glob("[!.]*.blood"))
    for directory in ("tests", "comparison/boundary"):
        files.extend((ROOT / directory).rglob("*.py"))
    for source in files:
        file = dest / source.relative_to(ROOT)
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, file)
    shutil.copytree(ROOT / "conformance", dest / "conformance",
                    ignore=shutil.ignore_patterns("__pycache__"))
    room = dest / "src/blood/room.blood"
    # Keep the unpatched source inside this disposable tree. The earlier
    # timing controls still have to run on the same baseline.
    baseline = dest / Path(__file__).relative_to(ROOT).with_name("room.original")
    baseline.write_text(preimage.source(preimage.ROOM))
    (dest/preimage.IDLE).write_text(preimage.source(preimage.IDLE))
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
