"""Omit a speculative helper hint on a lone partial request, preserving the watchdog."""
from argparse import ArgumentParser
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import armed_idle, build, look_build, marks, release_move
from ..switch_build import change


RULE = """
priv fn lone_head(reports: u64, remaining: u64, used: u64, bytes: u64, large: bool, closing: bool, pending: bool) -> bool {
    reports == 1 && remaining == 0 && used != 0 && bytes != 0 && !large && !closing && !pending
}
"""

CHOICE = """                let remaining = state.due.len()
                let pending_upload = guest.upload is .Some(_)
                let skip = lone_head(reports, remaining, guest.used, guest.head.len(), guest.large, guest.closing, pending_upload)
"""

PUBLISH = "                set_aside(listener, move state, std.sys.Clock.now())"
OFFER = "if !quick && listener.room.free.load(.SeqCst) > 0"


def workers(src, marked=False):
    src = change(src, "\n    let state = move watch", "\n    let state = move watch\n    let reports: u64 = 0")
    src = change(src, "        if welcome(listener,", "        reports = state.events.len()\n        if welcome(listener,")
    if not marked:
        src = change(src, PUBLISH + "\n                " + OFFER,
                     CHOICE + PUBLISH + "\n                if !quick && listener.room.free.load(.SeqCst) > 0 && !skip")
    else:
        src = change(src, "                let turn = state.turn + 1", CHOICE + "                let turn = state.turn + 1")
        src = change(src, OFFER + """ {
                    guest.signal = send_tagged(listener, .Tagged { part: guest.room_id, turn })
                }""", """let available = listener.room.free.load(.SeqCst) > 0
                if !quick && available {
                    guest.signal = if skip { 4 } else { send_tagged(listener, .Tagged { part: guest.room_id, turn }) }
                }
                guest.report_count = reports
                guest.left_count = remaining
                guest.prior = guest.used
                guest.prefix_size = guest.head.len()
                guest.was_large = if guest.large { 1 } else { 0 }
                guest.was_closing = if guest.closing { 1 } else { 0 }
                guest.was_pending = if pending_upload { 1 } else { 0 }
                guest.available = if available { 1 } else { 0 }""")
        fields = "report_count left_count prior prefix_size was_large was_closing was_pending available".split()
        take = "".join(f"    let {k} = guest.{k}\n    guest.{k} = 0\n" for k in fields)
        src = change(src, "    let sent = guest.signal", take + "    let sent = guest.signal")
        src = change(src, "$write $finish", "$write $finish " + " ".join("$" + k for k in fields))
    return src + RULE


def compile_host(binary, store=False, marked=False):
    candidate = build.candidate
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / "src/blood/shutdown.blood"

        def plain(src, first):
            if not marked:
                path.write_text(workers(path.read_text()))
            return armed_idle.armed(candidate(src, first))

        def observe(folder, src):
            src = look_build.observe(folder, src)
            path.write_text(workers(path.read_text(), True))
            return change(src, "    signal: u64 = 0,", """    signal: u64 = 0,
    report_count: u64 = 0,
    left_count: u64 = 0,
    prior: u64 = 0,
    prefix_size: u64 = 0,
    was_large: u64 = 0,
    was_closing: u64 = 0,
    was_pending: u64 = 0,
    available: u64 = 0,""")

        with patch.object(build, "TemporaryDirectory", return_value=nullcontext(tmp)), \
                patch.object(build, "candidate", plain), patch.object(marks, "marks", observe):
            release_move.compile_host(binary, marked, store)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--store", action="store_true")
    mode.add_argument("--marked", action="store_true")
    compile_host(**vars(parser.parse_args()))
