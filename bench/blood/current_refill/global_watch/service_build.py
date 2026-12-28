"""Add monotonic marks around the ordinary guarded example's reply path."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from ..switch_build import change, preimage
from . import build, marks


def observe(root, src):
    preimage.trace_output(root, departures=True)
    path = root / "src/blood/application.blood"
    application = change(path.read_text(), "            if next != .Request { return }", """            if next != .Request { return }
            visit.head_at = std.sys.Clock.now()
            visit.sequence = i
            visit.requests += 1""")
    application = change(application, "                match encoded {", """                visit.write_at = std.sys.Clock.now()
                match encoded {""")
    application = change(application, "                if left {", """                visit.done_at = std.sys.Clock.now()
                if left {""")
    path.write_text(application)
    path = root / "src/blood/shutdown.blood"
    workers = change(path.read_text(), "    let first = guest.used",
                     "    let first = guest.used\n    let called = guest.called")
    workers = change(workers, "    leave_nest(mut visit)", r"""    if visit.requests != 0 {
        let accepted = guest.began
        let place = guest.place
        let count = visit.requests
        let sequence = visit.sequence
        let head = visit.head_at
        let write = visit.write_at
        let finish = visit.done_at
        std.sys.Stdio.write_out("$accepted $place $sequence $count $called $began $head $write $finish\n") ?? ()
    }
    leave_nest(mut visit)""")
    path.write_text(workers)
    return change(marks.output(src), "priv linear struct Visit {", """priv linear struct Visit {
    requests: u64 = 0,
    sequence: u64 = 0,
    head_at: u64 = 0,
    write_at: u64 = 0,
    done_at: u64 = 0,""")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    with patch.object(marks, "marks", observe):
        build.build(args.out.resolve(), guarded=True, public=True, marked=True)
