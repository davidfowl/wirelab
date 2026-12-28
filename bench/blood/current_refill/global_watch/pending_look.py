"""Coalesce only slow-visit Look messages. Other wake sources remain independent."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import build, look_build, marks, service_build
from ..switch_build import change


def room(src, marked):
    if marked:
        src = look_build.room(src)
    else:
        src = change(src, "    Look,", "    Look,\n    Nudge,")
        src = change(src, "        .Look => {},", "        .Look => {},\n        .Nudge => {},")
        tagged = look_build.room_for_send(src)
        src += "\n" + tagged
    src = change(src, "priv struct Room {", """priv struct Room {
    pending_look: std.sync.Atomic<bool> = std.sync.Atomic.new<bool>(false),""")
    return src + """
priv fn offer_slow(listener: Acceptor, move job: Job) -> u64 needs { std.sys.Net } {
    if listener.room.pending_look.swap(true, .SeqCst) {
        drop_job(move job)
        return 4
    }
    let status = send_tagged(listener, move job)
    if status != 1 {
        let _ = listener.room.free.fetch_add(1, .SeqCst)
        listener.room.pending_look.store(false, .SeqCst)
    }
    status
}
"""


CLEAR = "listener.room.pending_look.store(false, .SeqCst)"


def workers(src, marked):
    if marked:
        src = look_build.workers(src)
        src = change(src, "guest.signal = send_tagged(", "guest.signal = offer_slow(")
        src = change(src, "            pending = turn", "            " + CLEAR + "\n            pending = turn")
        return change(src, '                std.sys.Stdio.write_out("drain',
                      '                ' + CLEAR + '\n                std.sys.Stdio.write_out("drain')
    src = change(src, "{ send_job(listener, .Look) }", "{ let _ = offer_slow(listener, .Nudge) }")
    src = change(src, "            .Look => {},", "            .Look => {},\n            .Nudge => { " + CLEAR + " },")
    return change(src, "        .Ok(.Look) => .Again,", """        .Ok(.Look) => .Again,
        .Ok(.Nudge) => {
            """ + CLEAR + """
            .Again
        },""")


def compile_host(binary, marked, store):
    def apply(root, src):
        path = root / "src/blood/shutdown.blood"
        if marked:
            src = service_build.observe(root, src)
        path.write_text(workers(path.read_text(), marked))
        return room(src, marked)

    if marked:
        with patch.object(marks, "marks", apply):
            build.build(binary.resolve(), guarded=True, public=True, marked=True)
    else:
        from tempfile import TemporaryDirectory
        from contextlib import nullcontext
        old = build.candidate
        with TemporaryDirectory() as tmp:
            with patch.object(build, "TemporaryDirectory", return_value=nullcontext(tmp)), \
                    patch.object(build, "candidate", lambda *args: apply(Path(tmp), old(*args))):
                build.build(binary.resolve(), guarded=True, public=not store)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--marked", action="store_true")
    mode.add_argument("--store", action="store_true")
    args = parser.parse_args()
    compile_host(args.binary, args.marked, args.store)
