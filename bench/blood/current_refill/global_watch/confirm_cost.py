"""Clip a single jump across Blood's quick threshold in the armed trial."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import armed_idle, build, look_build, marks, release_move
from ..switch_build import change

OLD = "    listener.room.cost.store(before - before / 8 + sample / 8, .Relaxed)"
NEW = """    let average = before - before / 8 + sample / 8
    let updated = if before < QUICK_NS && average > QUICK_NS { QUICK_NS } else { average }
    listener.room.cost.store(updated, .Relaxed)"""


def update(src):
    return change(src, OLD, NEW)


def observe(root, src):
    src = look_build.observe(root, src)
    src = change(src, "priv fn note_cost(listener: Acceptor, spent: u64) {",
                 "priv fn note_cost(listener: Acceptor, spent: u64) -> (u64, u64) {")
    src = change(src, NEW, NEW + "\n    (before, updated)")
    path = root / "src/blood/shutdown.blood"
    workers = change(path.read_text(), "    note_cost(listener, if visit.used",
                     "    let (prior_cost, next_cost) = note_cost(listener, if visit.used")
    workers = change(workers, "$write $finish", "$write $finish $prior_cost $spent $next_cost")
    path.write_text(workers)
    return src


def compile_host(binary, store=False, marked=False):
    candidate = build.candidate

    def adapt(src, first):
        return update(armed_idle.armed(candidate(src, first)))

    with patch.object(build, "candidate", adapt), patch.object(marks, "marks", observe):
        release_move.compile_host(binary, marked=marked, store=store)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--store", action="store_true")
    variant.add_argument("--marked", action="store_true")
    compile_host(**vars(parser.parse_args()))
