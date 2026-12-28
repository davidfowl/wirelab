"""Build the ordinary store and disposable quick-watch comparison (#303)."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .switch_build import change, spacing, switch

MAIN = "0fd78bd564cc2c3bc9f6cea2754f1dae9f0ae1c3"
ARMS = ("shipping", "stable", "share")


def share(room):
    return change(room, "if state.due.len() < most { state.due.push_linear(move guest) }",
                  """let help = most == NEVER && state.due.len() >= 8 && listener.room.free.load(.SeqCst) > 4
                if !help && state.due.len() < most { state.due.push_linear(move guest) }""")


def build(out, name, example=False):
    base = MAIN if name == "shipping" else spacing.BASE
    dest = out / ("blood" if example else "stores") / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        files = subprocess.check_output(["git", "archive", base, "*.blood"], cwd=spacing.ROOT)
        subprocess.run(["tar", "-xC", root], input=files, check=True)
        if name != "shipping":
            room = root / "src/blood/room.blood"
            stable = switch(room.read_text(), same=True, trace=False)
            room.write_text(share(stable) if name == "share" else stable)
        db = root / "db"
        db.mkdir()
        app = "examples/blood" if example else "comparison/boundary/blood"
        for args in (["check"], ["lint"], ["build", "-o", dest]):
            subprocess.run(["blood", "--db", db, *args], cwd=root/app, check=True)
        print(name, app, sha256(dest.read_bytes()).hexdigest(), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    for arm in ARMS:
        build(args.out.resolve(), arm)
    build(args.out.resolve(), "share", example=True)
