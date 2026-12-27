"""Exercise every split of the request following a large Blood reply."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import sleep

from tests.library import large_replies as large
from ..slow_replies.dispatch.build import ROOT, STORE
from .build import SIZE_POLICIES, change, digest

# The original cost comparison predates the 5 ms wait after large replies.
PIN = "61ffac6521701d9669f0f4e87447c24becb31a83"


def build(out, policy):
    with TemporaryDirectory() as tmp:
        tree = Path(tmp)
        source = subprocess.check_output(["git", "archive", PIN, "*.blood"], cwd=ROOT)
        subprocess.run(["tar", "-xC", tree], input=source, check=True)
        change(tree / "src/blood", policy)
        for command in (["check"], ["lint"], ["build", "-o", "store"]):
            subprocess.run(["blood", *command], cwd=tree / STORE, check=True)
        shutil.copy(tree / STORE / "store", out)
    print(PIN, policy, digest(out), flush=True)


def splits(port):
    first = large.request(b"GET", b"/large")
    next_get = large.request(b"GET", b"/small")
    count = 0
    for delay in large.PAUSES:
        for cut in range(1, len(next_get)):
            with large.connect(port) as peer, peer.makefile("rb") as reader:
                peer.sendall(first)
                large.reply(reader, 200, large.LARGE)
                sleep(delay)
                peer.sendall(next_get[:cut])
                sleep(max(large.PAUSES))
                peer.sendall(next_get[cut:] + first)
                large.reply(reader, 200, large.SMALL)
                large.reply(reader, 200, large.LARGE)
                count += 1
    return count


def check(store, policy):
    cmd = [str(store)]
    port = large.STORES["blood"][1]
    with large.server([*cmd, str(port)], port) as proc:
        with large.connect(port) as writer:
            for key, value in ((b"/small", large.SMALL), (b"/large", large.LARGE)):
                large.exchange(writer, b"PUT", key, value, 201, b"")
        count = splits(port)
        assert proc.poll() is None
    print(policy, digest(store), count, "split exchanges", flush=True)
    large.STORES[policy] = (cmd, port)
    large.check(policy)


if __name__ == "__main__":
    if not __debug__:
        sys.exit("run with assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--only", choices=(*SIZE_POLICIES, "rounded"))
    args = parser.parse_args()
    args.directory.mkdir(exist_ok=True)
    for name in (args.only,) if args.only else (*SIZE_POLICIES, "rounded"):
        (build if args.build else check)(args.directory.resolve() / name, name)
