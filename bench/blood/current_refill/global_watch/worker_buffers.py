"""Bound receive, replay and response allocations together on the armed listener."""
from argparse import ArgumentParser
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import armed_move, build, head_spare, receive_spare, reply_spare
from ..switch_build import change


def workers(src):
    src = head_spare.workers(reply_spare.workers(src))
    init = "    let backup = std.bytes.Bytes.new()"
    src = head_spare.twice(src, init, init + "\n    let rx = std.bytes.Bytes.new()")
    src = head_spare.twice(src, "move guest, mut spare, mut backup)",
                          "move guest, mut spare, mut backup, mut rx)")
    src = change(src, "mut backup: std.bytes.Bytes)", "mut backup: std.bytes.Bytes, mut rx: std.bytes.Bytes)")
    src = change(src, "guest.place, mut visit, mut spare, mut backup,",
                 "guest.place, mut visit, mut spare, mut backup, mut rx,")
    return change(src, "    finish_reply_buffer(mut spare)",
                  "    finish_receive(mut rx, mut visit.head)\n    finish_reply_buffer(mut spare)") + receive_spare.RECEIVE


def application(src):
    src = head_spare.application(reply_spare.application(src))
    sig = "index: u64, mut visit: Visit, mut tx: std.bytes.Bytes, mut head: std.bytes.Bytes,"
    src = head_spare.twice(src, sig, sig + " mut rx: std.bytes.Bytes,")
    src = change(src, "mut visit, mut tx, mut head, pair, flush,",
                 "mut visit, mut tx, mut head, mut rx, pair, flush,")
    return change(src, "    let rx = std.mem.replace<std.bytes.Bytes>(mut visit.head, std.bytes.Bytes.new())",
                  "    let pending = visit.upload is .Some(_)\n    start_receive(mut rx, mut visit.head, pending)")


def standalone(src):
    src = head_spare.standalone(reply_spare.standalone(src))
    init = "    let backup = std.bytes.Bytes.new()"
    src = change(src, init, init + "\n    let input = std.bytes.Bytes.new()")
    return change(src, "0, mut visit, mut tx, mut backup,", "0, mut visit, mut tx, mut backup, mut input,")


def compile_host(binary, store=False):
    candidate = build.candidate
    with TemporaryDirectory() as tmp:
        def transform(src, first):
            for name, edit in (("application", application), ("shutdown", workers), ("idle", head_spare.idle),
                               ("listener", standalone), ("fixture", standalone)):
                path = Path(tmp) / "src/blood" / (name + ".blood")
                path.write_text(edit(path.read_text()))
            return candidate(src, first)

        with patch.object(build, "TemporaryDirectory", return_value=nullcontext(tmp)), \
                patch.object(build, "candidate", transform):
            armed_move.compile_host(binary, store)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--store", action="store_true")
    compile_host(**vars(parser.parse_args()))
