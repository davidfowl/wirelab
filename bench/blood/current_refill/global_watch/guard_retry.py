"""Hold the first Look recipient before take_up in the fixed and quiet examples."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import build, current_main, idle_guard, marks
from ..switch_build import change, with_output


def workers(src, force):
    if force:
        src = change(src, "                if !quick && listener.room.free.load(.SeqCst) > 1",
                     """                if guest.used == 1 && guest.head.len() != 0 { quick = true }
                if !quick && listener.room.free.load(.SeqCst) > 1""")
    src = change(src, "priv fn without_watch(listener: Acceptor) -> Step needs { std.sys.Net }",
                 "priv fn without_watch(listener: Acceptor) -> Step needs { std.sys.Net, std.sys.Clock, std.sys.Stdio, std.tasks.Tasks }")
    src = change(src, "        .Ok(.Look) => .Again,", r"""        .Ok(.Look) => {
            let at = std.sys.Clock.now()
            if listener.room.delay.swap(false, .SeqCst) {
                std.sys.Stdio.write_out("hold $at\n") ?? ()
                std.tasks.sleep(std.time.millis(200)) ?? ()
                let awake = std.sys.Clock.now()
                std.sys.Stdio.write_out("awake $awake\n") ?? ()
            } else { std.sys.Stdio.write_out("look $at\n") ?? () }
            .Again
        },""")
    prefix, src = src.split("priv fn with_watch(")
    src = prefix + "priv fn with_watch(" + change(src, "    let state = move watch", r"""    let state = move watch
    let stamp = state.returned
    let got = std.sys.Clock.now()
    std.sys.Stdio.write_out("got $stamp $got\n") ?? ()""")
    src = change(src, """                set_aside(listener, move state, std.sys.Clock.now())
                if !quick""", """                let stamp = std.sys.Clock.now()
                if quick && guest.used == 1 && guest.head.len() != 0 {
                    guest.stall = stamp
                    listener.room.delay.store(true, .SeqCst)
                }
                set_aside(listener, move state, stamp)
                if !quick""")
    return change(src, "    let first = guest.used", r"""    let first = guest.used
    if guest.stall != 0 {
        let stamp = guest.stall
        guest.stall = 0
        let start = std.sys.Clock.now()
        std.sys.Stdio.write_out("begin $stamp $start\n") ?? ()
        std.tasks.sleep(std.time.millis(200)) ?? ()
        let end = std.sys.Clock.now()
        std.sys.Stdio.write_out("resume $end\n") ?? ()
    }""")


def room(src, late):
    src = with_output(marks.output(src), ["guard_watch", "guard_open", "keep_for_workers"])
    src = change(src, "    dog: std.sync.Mutex<Option", "    delay: std.sync.Atomic<bool>,\n    dog: std.sync.Mutex<Option")
    src = change(src, "        dog: std.sync.Mutex.new", "        delay: std.sync.Atomic.new<bool>(false),\n        dog: std.sync.Mutex.new")
    src = change(src, "priv linear struct Guest {", "priv linear struct Guest {\n    stall: u64 = 0,")
    src = change(src, "    due: Vec<Guest>,", "    due: Vec<Guest>,\n    returned: u64 = 0,")
    src = change(src, "    let holder: Option<Watch> = .Some(move watch)",
                 "    watch.returned = now\n    let holder: Option<Watch> = .Some(move watch)")
    src = change(src, " { offered = now }", r""" {
                offered = now
                std.sys.Stdio.write_out("offer $since $now\n") ?? ()
            }""")
    src = change(src, "{ offered = keep_for_workers(listener, options, control, move watch) }", r"""{
                let stamp = watch.returned
                offered = keep_for_workers(listener, options, control, move watch)
                std.sys.Stdio.write_out("retry $stamp $since $now $offered\n") ?? ()
            }""")
    if late:
        src = change(src, "now >= since + WATCH_NS",
                     "now >= since + (if since == offered { 500000000 } else { WATCH_NS })")
    return src


def compile_host(binary, fixed=False, late=False, force=False):
    def observe(root, src):
        marks.preimage.trace_output(root, departures=True)
        path = root / "src/blood/shutdown.blood"
        path.write_text(workers(path.read_text(), force))
        return room(src, late)

    make = build.build

    def marked(*args, **kwargs):
        kwargs["marked"] = True
        make(*args, **kwargs)

    with patch.object(marks, "marks", observe), patch.object(build, "build", marked):
        if fixed:
            current_main.compile_host(binary, fixed=True)
        else:
            idle_guard.compile_host(binary)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--fixed", action="store_true")
    parser.add_argument("--late", action="store_true")
    parser.add_argument("--force", action="store_true")
    compile_host(**vars(parser.parse_args()))
