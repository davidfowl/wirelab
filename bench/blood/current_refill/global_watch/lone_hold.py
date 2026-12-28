"""Hold a skipped continuation while a second socket becomes ready in the same room."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import lone_head, look_build
from ..switch_build import change


def build(binary, late=False):
    original_workers, original_room = lone_head.workers, look_build.room

    def delay(src, marked):
        src = original_workers(src, marked)
        src = change(src, "let estimate = listener.room.cost.load(.Relaxed)", "let estimate: u64 = 50001")
        return change(src, "    let first = guest.used", r"""    let first = guest.used
    if guest.signal == 4 && first == 1 {
        let held = std.sys.Clock.now()
        std.sys.Stdio.write_out("hold $held\n") ?? ()
        std.tasks.sleep(std.time.millis(200)) ?? ()
        let resumed = std.sys.Clock.now()
        std.sys.Stdio.write_out("resume $resumed\n") ?? ()
    }""")

    def room(src):
        src = original_room(src)
        if late:
            src = change(src, "now >= since + WATCH_NS", "now >= since + 500000000")
        return src

    with patch.object(lone_head, "workers", delay), patch.object(look_build, "room", room):
        lone_head.compile_host(binary, marked=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--late", action="store_true")
    build(**vars(parser.parse_args()))
