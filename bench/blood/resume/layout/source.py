"""Verify both generated source trees differ only by the packed field transformation."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from ..packed import build, run
from .run import LAYOUTS

PIN = "9cecc42936f2f4982eb39f5a91d2e83d485309de"


def sources(tree):
    return {p.relative_to(tree): p.read_bytes() for p in tree.rglob("*.blood")}


def check():
    subprocess.run(["git", "diff", "--exit-code", build.BASE, PIN, "--", "*.blood"],
                   cwd=build.previous.ROOT, check=True)
    with TemporaryDirectory() as temp:
        wide, packed = (Path(temp)/name for name in LAYOUTS)
        for name, tree in zip(LAYOUTS, (wide, packed), strict=True):
            tree.mkdir()
            build.prepare(tree, name, False)
        a, b = sources(wide), sources(packed)
        changed = {str(k) for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
        run.require(changed == {"src/blood/room.blood", "src/blood/shutdown.blood"}, "layout files")
        build.pack(wide / "src/blood", "packed")
        run.require(sources(wide) == b, "unrelated change")
        print(len(b), "Blood files agree after applying just the position edit")
    run.report(run.HERE)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path)
    args = parser.parse_args()
    check()
    if args.build:
        for name in LAYOUTS:
            build.build(args.build.resolve(), name, False)
