"""Combine two pinned, previously separate Blood experiments in temporary trees."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from tests.server.partial_heads.build import COPY, TRANSFER, change
from tests.server.partial_heads.cursor.build import instrument
from tests.server.partial_heads.cursor.timing import PINS, digest
from tests.server.slow_replies.dispatch.build import ROOT, edit

BASE = "7780e93ade2d29589a2a9755e9f2a10ecd697933"
VARIANTS = ("copy", "cursor", "forget", "recopy")


def prepare(tree, variant, trace):
    source = subprocess.check_output(["git", "archive", BASE, "*.blood"], cwd=ROOT)
    subprocess.run(["tar", "-xC", tree], input=source, check=True)
    wire = tree / "src/blood"
    if variant != "copy":
        paths = ["src/blood/" + name + ".blood" for name in ("idle", "room", "shutdown")]
        patch = subprocess.check_output(["git", "diff", PINS["copy"], PINS["cursor"], "--", *paths], cwd=ROOT)
        subprocess.run(["git", "apply", "-"], cwd=tree, input=patch, check=True)
        # Keep the current two-argument assertions as well as the older
        # split tests. Only the experimental function takes a third input.
        tests = wire / "idle_tests.blood"
        old = subprocess.check_output(["git", "show", PINS["copy"] + ":src/blood/idle_tests.blood"],
                                      cwd=ROOT, text=True)
        extra = subprocess.check_output(["git", "show", PINS["cursor"] + ":src/blood/idle_tests.blood"],
                                        cwd=ROOT, text=True)
        if not extra.startswith(old):
            raise ValueError("cursor tests no longer additive")
        tests.write_text(tests.read_text().replace("lengthens(", "from_prefix(") + """
priv fn from_prefix(bytes: [u8], from: u64) -> bool {
    lengthens(bytes, from, line_after(bytes[0..from], 0, 0))
}
""" + extra[len(old):])
        change(wire, "rounded")
        if variant == "recopy":
            edit(wire / "idle.blood", (TRANSFER, COPY))
    if trace:
        instrument(wire, variant)
        edit(wire / "room.blood", ("    prefix: u64 = 0,", """    copied: u64 = 0,
    prefix: u64 = 0,"""))
        idle = wire / "idle.blood"
        # The recopy control has two copy sites.
        code = idle.read_text()
        if code.count(COPY) != (2 if variant == "recopy" else 1):
            raise ValueError("unexpected copy sites")
        idle.write_text(code.replace(COPY, "        visit.copied = rx.len()\n    " + COPY))
        edit(wire / "shutdown.blood",
             ("        let prior = visit.prefix", """        let copied = visit.copied
        let cap = visit.head.cap()
        let prior = visit.prefix"""),
             ("$guest_bytes $seat_bytes", "$guest_bytes $seat_bytes $copied $cap"))
    return tree / "examples/blood"


def build(root, variant, trace):
    out = root / ("checked" if trace else "plain") / variant
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as tmp:
        example = prepare(Path(tmp), variant, trace)
        if not trace:
            subprocess.run(["blood", "--db", str(root / "db"), "test", "idle_tests.blood"],
                           cwd=Path(tmp) / "src/blood", check=True)
        for command in (["check"], ["lint"], ["build", "-o", str(out)]):
            subprocess.run(["blood", "--db", str(root / "db"), *command], cwd=example, check=True)
    print(BASE, variant, trace, digest(out), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--only", choices=VARIANTS)
    args = parser.parse_args()
    if args.only in VARIANTS[2:] and not args.trace:
        parser.error("the controls require --trace")
    root = args.root.resolve()
    (root / "db").mkdir(parents=True, exist_ok=True)
    for variant in (VARIANTS if args.trace else VARIANTS[:2]):
        if not args.only or variant == args.only:
            build(root, variant, args.trace)
