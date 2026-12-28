"""Lend one small output buffer per Blood worker, never a parked write."""
from argparse import ArgumentParser
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import build, occupancy, scratch
from ..switch_build import change

RECYCLE = """
priv const MAX_REPLY_SPARE: u64 = 512

priv fn finish_reply_buffer(mut tx: std.bytes.Bytes) {
    if tx.cap() > MAX_REPLY_SPARE {
        tx = std.bytes.Bytes.new()
    } else {
        tx.clear()
    }
}
"""


def workers(src):
    src = scratch.worker_spare(src, "    let visit = Visit {",
                               "    finish_reply_buffer(mut spare)\n    leave_nest(mut visit)")
    return change(src, "guest.place, mut visit,", "guest.place, mut visit, mut spare,") + RECYCLE


def application(src):
    signature = "    index: u64, mut visit: Visit,\n    pair:"
    if src.count(signature) != 2:
        raise ValueError("expected both service entry points")
    src = src.replace(signature, "    index: u64, mut visit: Visit, mut tx: std.bytes.Bytes,\n    pair:")
    src = change(src, "index, mut visit, pair, flush,", "index, mut visit, mut tx, pair, flush,")
    return change(src, "    let tx = std.bytes.Bytes.new()\n    let head =", "    let head =")


def standalone(src):
    src = change(src, "    defer { let Visit { .. } = move visit }",
                 "    defer { let Visit { .. } = move visit }\n    let tx = std.bytes.Bytes.new()")
    return change(src, ".None, .None, 0, mut visit,", ".None, .None, 0, mut visit, mut tx,")


def compile_host(out, example):
    original = build.candidate
    with TemporaryDirectory() as tmp:
        def transform(src, first):
            for name, edit in (("application", application), ("shutdown", workers),
                               ("listener", standalone), ("fixture", standalone)):
                path = Path(tmp) / "src/blood" / (name + ".blood")
                path.write_text(edit(path.read_text()))
            return original(src, first)

        with patch.object(build, "TemporaryDirectory", return_value=nullcontext(tmp)), \
                patch.object(build, "candidate", transform):
            occupancy.compile_host(out, example)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    compile_host(args.binary, args.example)
