"""Return the idle guest when a rival watch made room during the final poll."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import build, reservation
from ..switch_build import change

AFTER_POLL = """    if ready_now(guest.peer) { return .Some(move guest) }"""
RESTORE = """
    // The peer is still ours under the local table lock. Another
    // watch may have published a vacancy before advancing the epoch.
    if table.group is .Some(group) {
        if !(group.with { dir => choose(dir, 0, 0).full }) {
            sit(mut table, move guest)
            return .None
        }
    }"""


def protect(src):
    return change(src, AFTER_POLL, AFTER_POLL + RESTORE)


def compile_host(binary, example):
    original = reservation.guard
    with patch.object(reservation, "guard", lambda src: protect(original(src))):
        build.build(binary.resolve(), guarded=True, public=example)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    compile_host(args.binary, args.example)
