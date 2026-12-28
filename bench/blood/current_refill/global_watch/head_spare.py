"""Keep a separate, bounded replay buffer on each leaf worker."""
from argparse import ArgumentParser
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import armed_idle, build, reply_spare
from ..switch_build import change

CLEAN = """
priv const MAX_HEAD_SPARE: u64 = 512

priv fn finish_head(mut head: std.bytes.Bytes) {
    if head.cap() > MAX_HEAD_SPARE {
        head = std.bytes.Bytes.new()
    } else {
        head.clear()
    }
}

priv fn backup_request(mut head: std.bytes.Bytes, rx: std.bytes.Bytes) {
    head.clear()
    head.push_bytes(rx.view_of())
}
"""


def twice(src, before, after):
    if src.count(before) != 2:
        raise ValueError(before)
    return src.replace(before, after)


def workers(src):
    src = twice(src, "    let spare = std.bytes.Bytes.new()",
                "    let spare = std.bytes.Bytes.new()\n    let backup = std.bytes.Bytes.new()")
    src = twice(src, "move guest, mut spare)", "move guest, mut spare, mut backup)")
    src = change(src, "move guest: Guest, mut spare: std.bytes.Bytes)",
                 "move guest: Guest, mut spare: std.bytes.Bytes, mut backup: std.bytes.Bytes)")
    src = change(src, "guest.place, mut visit, mut spare,", "guest.place, mut visit, mut spare, mut backup,")
    return change(src, "    finish_reply_buffer(mut spare)",
                  "    finish_reply_buffer(mut spare)\n    finish_head(mut backup)") + CLEAN


def application(src):
    sig = "index: u64, mut visit: Visit, mut tx: std.bytes.Bytes,"
    src = twice(src, sig, sig + " mut head: std.bytes.Bytes,")
    src = change(src, "mut visit, mut tx, pair, flush,", "mut visit, mut tx, mut head, pair, flush,")
    src = change(src, "    let head = std.bytes.Bytes.new()\n    let selection =", "    let selection =")
    src = change(src, "            head.clear()\n            head.push_bytes(rx.view_of())",
                 "            backup_request(mut head, rx)")
    return change(src, """                        head.truncate(taken)
                        visit.head = std.mem.replace<std.bytes.Bytes>(mut head, std.bytes.Bytes.new())
                        visit.head.push_bytes(rx.view_of())""",
                  "                        keep_request(mut visit, mut head, taken, rx)")


def idle(src):
    return change(src, """    visit.head = std.mem.replace<std.bytes.Bytes>(mut head, std.bytes.Bytes.new())
    visit.head.push_bytes(rx.view_of())""", """    if head.cap() <= MAX_HEAD_SPARE {
        // Never give a small parked guest another client's spare capacity.
        visit.head.push_bytes(head.view_of())
    } else {
        visit.head = std.mem.replace<std.bytes.Bytes>(mut head, std.bytes.Bytes.new())
    }
    visit.head.push_bytes(rx.view_of())""")


def standalone(src):
    init = "    defer { let Visit { .. } = move visit }\n    let tx = std.bytes.Bytes.new()"
    src = change(src, init, init + "\n    let backup = std.bytes.Bytes.new()")
    return change(src, ".None, .None, 0, mut visit, mut tx,", ".None, .None, 0, mut visit, mut tx, mut backup,")


def compile_host(out, example):
    original = build.candidate
    with TemporaryDirectory() as tmp:
        def transform(src, first):
            for name, edit in (("application", application), ("shutdown", workers), ("idle", idle),
                               ("listener", standalone), ("fixture", standalone)):
                path = Path(tmp) / "src/blood" / (name + ".blood")
                path.write_text(edit(path.read_text()))
            return original(src, first)

        with patch.object(reply_spare, "TemporaryDirectory", return_value=nullcontext(tmp)), \
                patch.object(build, "candidate", transform):
            armed_idle.compile_host(out, example)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    compile_host(args.binary, args.example)
