"""Keep the receive buffer on a worker and the parked prefix on its own connection."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import armed_idle, head_spare, reply_spare
from ..switch_build import change

RECEIVE = """
priv const SMALL_PREFIX: u64 = 512

priv fn start_receive(mut rx: std.bytes.Bytes, mut saved: std.bytes.Bytes, pending: bool) {
    if !pending && saved.cap() <= SMALL_PREFIX {
        if saved.len() != 0 {
            rx.push_bytes(saved.view_of())
            saved.clear()
        }
    } else {
        rx = std.mem.replace<std.bytes.Bytes>(mut saved, std.bytes.Bytes.new())
    }
}

priv fn finish_receive(mut rx: std.bytes.Bytes, mut saved: std.bytes.Bytes) {
    if rx.cap() > 2 * IO_BLOCK_BYTES {
        rx = std.bytes.Bytes.new()
    } else {
        rx.clear()
    }
    if saved.len() == 0 && saved.cap() > 0 { saved = std.bytes.Bytes.new() }
}
"""


def workers(src):
    src = head_spare.twice(src, "    let spare = std.bytes.Bytes.new()",
                           "    let spare = std.bytes.Bytes.new()\n    let rx = std.bytes.Bytes.new()")
    src = head_spare.twice(src, "move guest, mut spare)", "move guest, mut spare, mut rx)")
    src = change(src, "move guest: Guest, mut spare: std.bytes.Bytes)",
                 "move guest: Guest, mut spare: std.bytes.Bytes, mut rx: std.bytes.Bytes)")
    src = change(src, "guest.place, mut visit, mut spare,", "guest.place, mut visit, mut spare, mut rx,")
    return change(src, "    finish_reply_buffer(mut spare)",
                  "    finish_receive(mut rx, mut visit.head)\n    finish_reply_buffer(mut spare)") + RECEIVE


def application(src):
    sig = "index: u64, mut visit: Visit, mut tx: std.bytes.Bytes,"
    src = head_spare.twice(src, sig, sig + " mut rx: std.bytes.Bytes,")
    src = change(src, "mut visit, mut tx, pair, flush,", "mut visit, mut tx, mut rx, pair, flush,")
    return change(src, "    let rx = std.mem.replace<std.bytes.Bytes>(mut visit.head, std.bytes.Bytes.new())",
                  "    let pending = visit.upload is .Some(_)\n    start_receive(mut rx, mut visit.head, pending)")


def standalone(src):
    init = "    defer { let Visit { .. } = move visit }\n    let tx = std.bytes.Bytes.new()"
    src = change(src, init, init + "\n    let input = std.bytes.Bytes.new()")
    return change(src, ".None, .None, 0, mut visit, mut tx,", ".None, .None, 0, mut visit, mut tx, mut input,")


def compile_host(binary, example):
    before = reply_spare.application, reply_spare.workers, reply_spare.standalone
    with patch.object(reply_spare, "application", lambda src: application(before[0](src))), \
            patch.object(reply_spare, "workers", lambda src: workers(before[1](src))), \
            patch.object(reply_spare, "standalone", lambda src: standalone(before[2](src))):
        armed_idle.compile_host(binary, example)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    compile_host(args.binary, args.example)
