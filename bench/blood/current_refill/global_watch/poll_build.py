"""Bracket the poll that sent a split head to a Blood worker."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import kernel_build, service_build
from ..switch_build import change

ORIGINAL = service_build.observe


def observe(root, src):
    src = ORIGINAL(root, src)
    src = change(src, "priv linear struct Watch {", """priv linear struct Watch {
    poll_start: u64 = 0,
    poll_end: u64 = 0,""")
    wait = "    let _ = std.sys.Poll.wait(mut state.poll, mut state.events, wait) ?? 0"
    src = change(src, wait, "    state.poll_start = std.sys.Clock.now()\n" + wait +
                 "\n    state.poll_end = std.sys.Clock.now()")
    src = change(src, "priv linear struct Guest {", """priv linear struct Guest {
    poll_start: u64 = 0,
    poll_end: u64 = 0,
    position: u64 = 0,
    batch_size: u64 = 0,""")
    src = change(src, "            if move called is .Some(guest) {\n                if state.due.len()",
                 """            if move called is .Some(guest) {
                guest.poll_start = state.poll_start
                guest.poll_end = state.poll_end
                guest.position = n
                guest.batch_size = count
                if state.due.len()""")
    path = root / "src/blood/shutdown.blood"
    workers = change(path.read_text(), "    let called = guest.called", """    let called = guest.called
    let poll_start = guest.poll_start
    let poll_end = guest.poll_end
    let position = guest.position
    let batch_size = guest.batch_size
    guest.poll_start = 0
    guest.poll_end = 0
    guest.position = 0
    guest.batch_size = 0""")
    path.write_text(change(workers, r'$finish\n"', r'$finish $poll_start $poll_end $position $batch_size\n"'))
    return src


def compile_host(path):
    with patch.object(service_build, "observe", observe):
        kernel_build.compile_host(path)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    compile_host(parser.parse_args().binary)
