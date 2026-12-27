"""Exercise the original slow-reader, exact-budget, timeout and stop guards."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from tests.library import outcomes, slow_replies
from .. import check
from .build import POLICIES, prepare


def adapters(out):
    out.mkdir()
    for policy in POLICIES:
        with TemporaryDirectory() as directory:
            tree = Path(directory) / "tree"
            prepare(tree, policy)
            path = tree / "tests/library/blood"
            subprocess.run(["blood", "build", "-o", "checks"], cwd=path, check=True)
            shutil.copy2(path / "checks", out / policy)


def verify(out, stores):
    for name, store in zip(POLICIES, stores, strict=True):
        slow_replies.STORES[name] = ([str(store.resolve())], slow_replies.STORES["blood"][1])
        slow_replies.check(name)
        for edge in (False, True):
            for row in check.capture("blood", store, check.PORTS["blood"], edge):
                check.check(row)
                print(name, row["count"], row["short"], row.get("extra"),
                      [i+1 for i, r in enumerate(row["peers"]) if r["end"] != "complete"], flush=True)
        cmd = [str(out / name), "--outcomes"]
        print(name, outcomes.unread_reply(cmd) + outcomes.stopping_reply(cmd), "outcomes", flush=True)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("requires assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--stores", type=Path, nargs=3, metavar=("ORDINARY", "GLANCE", "PARK"))
    args = parser.parse_args()
    if args.stores:
        verify(args.directory.resolve(), args.stores)
    else:
        adapters(args.directory.resolve())
