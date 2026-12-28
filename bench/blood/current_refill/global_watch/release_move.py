"""Keep the release time of the matching volunteer across all Blood watches."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import build, reservation
from ..switch_build import change


def room(src):
    src = change(src, "priv struct History {", """priv struct History {
    released: u64 = 0,""")
    for stamp in ("stamp", "NEVER"):
        src = change(src, f"publish_slot(table, place, {stamp})", f"publish_slot(table, place, {stamp}, 0)")
    src = change(src, "publish_slot(table, place, 0)", "publish_slot(table, place, 0, std.sys.Clock.now())")
    for signature in ("publish_slot(table: view Table", "publish_in(dir: view Directory, part: u64, width: u64"):
        src = change(src, signature + ", place: u64, stamp: u64)",
                     signature + ", place: u64, stamp: u64, released: u64)")
    src = change(src, "publish_in(dir, table.part, table.seats.len(), place, stamp)",
                 "publish_in(dir, table.part, table.seats.len(), place, stamp, released)")
    src = change(src, "if claimed_by(h.claim, part * width + place) { h.claim = 0 }", """if claimed_by(h.claim, part * width + place) {
                h.claim = 0
                if released > h.released { h.released = released }
            }""")
    return change(src, "let (epoch, claim) = dir.history.with { h => (h.epoch, h.claim) }",
                  """let (epoch, claim, released) = dir.history.with { h => (h.epoch, h.claim, h.released) }
    if released > turn.moved { turn.moved = released }""")


def compile_host(binary, marked, store, aligned=False):
    guard = reservation.guard
    with patch.object(reservation, "guard", lambda src: room(guard(src))):
        build.build(binary.resolve(), guarded=True, public=not store, marked=marked, aligned=aligned)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--marked", action="store_true")
    mode.add_argument("--store", action="store_true")
    mode.add_argument("--aligned", action="store_true")
    compile_host(**vars(parser.parse_args()))
