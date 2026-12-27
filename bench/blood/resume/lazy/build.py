"""Generate the native Blood example with an unchanged poll token."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..packed import build as reference
from ..packed.build import BASE, edit

CURRENT = "86f5cf772401f1ae1345aaa217a3aa62640e39cf"
prepare_cursor = reference.prepare

CODE = """
priv fn remember_line(parked: bool, bytes: u64, upload: bool) -> bool {
    parked && bytes != 0 && !upload
}

priv fn saved_line(start: u64) -> u32 {
    start.to_u32()
}

priv fn saved_count(used: u64) -> u32 {
    used.to_u32()
}
"""


def outside_git(tree):
    # git apply can silently skip files outside the current Git prefix.
    probe = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=tree,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    if probe.returncode == 0 and probe.stdout.strip() == "true":
        raise ValueError("set TMPDIR outside a Git working tree")


def prepare(tree, arm, trace):
    outside_git(tree)
    if arm != "lazy":
        raise ValueError("unexpected layout")
    example = prepare_cursor(tree, "cursor", trace)
    wire = tree / "src/blood"
    room, shutdown = wire / "room.blood", wire / "shutdown.blood"
    old = """    // Offset after the last LF in an unfinished request head (#291).
    line_start: u64 = 0,
"""
    code = room.read_text()
    if code.count(old) != 2 or code.count("    used: u64,") != 2:
        raise ValueError("layout changed")
    room.write_text(code.replace(old, "", 1).replace("    used: u64,", """    used: u32,
    line_start: u32 = 0,""", 1) + CODE)
    edit(shutdown, ("let first = guest.used", "let first = guest.used.to_u64()"),
         ("Visit { used: guest.used,", "Visit { used: first,"),
         ("line_start: guest.line_start,", "line_start: guest.line_start.to_u64(),"),
         ("    guest.used = visit.used", "    guest.used = saved_count(visit.used)"),
         ("    guest.line_start = visit.line_start", """    if remember_line(visit.parked, visit.head.len(), visit.upload is .Some(_)) {
        guest.line_start = saved_line(visit.line_start)
    }"""))
    if trace:
        # Read the actual field after the save instead of the local value.
        edit(shutdown, ("let start: u64 = visit.line_start", "let start: u64 = guest.line_start.to_u64()"))
    return example


def check_source():
    subprocess.run(["git", "diff", "--exit-code", BASE, CURRENT, "--", "*.blood"],
                   check=True, cwd=reference.previous.ROOT)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--trace", action="store_true")
    args = parser.parse_args()
    check_source()
    with patch.object(reference, "prepare", prepare):
        reference.build(args.root.resolve(), "lazy", args.trace)
