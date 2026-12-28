"""Add the existing port and turnover marks to the armed release build."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import armed_idle, build, release_move, reservation, seat_build
from ..switch_build import change


def compile_host(binary):
    candidate = build.candidate
    guard = reservation.guard
    observe = seat_build.observe

    def marked(root, src):
        # The turnover probe matches the original vacancy publication.
        # Preserve the matching release clock in that same call.
        old = "publish_slot(table, place, 0)"
        new = "publish_slot(table, place, 0, std.sys.Clock.now())"
        return change(observe(root, change(src, new, old)), old, new)

    with patch.object(build, "candidate", lambda src, first: armed_idle.armed(candidate(src, first))), \
            patch.object(reservation, "guard", lambda src: release_move.room(guard(src))), \
            patch.object(seat_build, "observe", marked):
        seat_build.compile_host(binary)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    compile_host(**vars(parser.parse_args()))
