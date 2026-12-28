"""Reuse only the watch's registration on the armed release listener."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import armed_idle, assist, build, release_move, reservation
from ..switch_build import change


def poll_effect(src, signature):
    return change(src, signature + " needs { std.sys.Net } {",
                  signature + " needs { std.sys.Net, std.sys.Poll } {")


def on_drop(src):
    src = poll_effect(src, "priv fn set_aside(listener: Acceptor, move watch: Watch, now: u64)")
    src = poll_effect(src, "priv fn drop_watch(move watch: Watch)")
    return change(src, "    let Watch { due, .. } = move watch",
                  "    release_pressure(mut watch)\n    let Watch { due, .. } = move watch")


def shutdown(src):
    return poll_effect(src, "priv fn Acceptor.release(move listener: Acceptor)")


def compile_host(binary, store=False):
    # Replace both assist transforms with cleanup only. No dispatch change.
    candidate, guard = build.candidate, reservation.guard
    with patch.object(build, "candidate", lambda src, first: armed_idle.armed(candidate(src, first))), \
            patch.object(reservation, "guard", lambda src: release_move.room(guard(src))), \
            patch.object(assist, "room", on_drop), patch.object(assist, "workers", shutdown):
        build.build(binary.resolve(), guarded=True, public=not store, pressure=True, assist=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--store", action="store_true")
    compile_host(**vars(parser.parse_args()))
