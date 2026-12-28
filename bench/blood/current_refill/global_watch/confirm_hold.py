"""Force one crossing and stall the first continuation with the watch aside."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import confirm_cost
from ..switch_build import change


def build(binary, late=False):
    original = confirm_cost.observe

    def observe(root, src):
        src = original(root, src)
        path = root / "src/blood/shutdown.blood"
        workers = change(path.read_text(), "        let estimate = listener.room.cost.load(.Relaxed)",
                         """        listener.room.cost.store(30000, .Relaxed)
        let (_, estimate) = note_cost(listener, 400000)""")
        path.write_text(change(workers, "    let first = guest.used", r"""    let first = guest.used
    if first == 1 && guest.head.len() != 0 {
        let held = std.sys.Clock.now()
        std.sys.Stdio.write_out("hold $held\n") ?? ()
        std.tasks.sleep(std.time.millis(200)) ?? ()
        let resumed = std.sys.Clock.now()
        std.sys.Stdio.write_out("resume $resumed\n") ?? ()
    }"""))
        if late:
            src = change(src, "now >= since + WATCH_NS", "now >= since + 500000000")
        return src

    with patch.object(confirm_cost, "observe", observe):
        confirm_cost.compile_host(binary, marked=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--late", action="store_true")
    build(**vars(parser.parse_args()))
