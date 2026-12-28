"""Observe the exact drain deadline and expiration branch of the marked seat build."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import vacant_probe
from ..switch_build import change


def observe(root, src):
    src = diagnostic(root, src)
    # EOF already has a separate field written only at a zero-byte read.
    src = change(src, "    previous_eof: u64 = 0,", """    previous_eof: u64 = 0,
    drain_start: u64 = 0,
    prior_start: u64 = 0,
    prior_limit: u64 = 0,
    prior_timer: u64 = 0,""")
    src = change(src, "    eof_at: Vec<u64>,", """    eof_at: Vec<u64>,
    starts: Vec<u64>,
    limits: Vec<u64>,
    timers: Vec<u64>,""")
    src = change(src, "        eof_at: Vec.filled<u64>(count, 0),", """        eof_at: Vec.filled<u64>(count, 0),
        starts: Vec.filled<u64>(count, 0),
        limits: Vec.filled<u64>(count, 0),
        timers: Vec.filled<u64>(count, 0),""")
    src = change(src, "    guest.closing = true", """    guest.drain_start = now
    guest.closing = true""")
    src = change(src, "    table.previous[place] = guest.began", """    table.starts[place] = guest.drain_start
    table.limits[place] = guest.until
    table.previous[place] = guest.began""")
    src = change(src, "if guest.closing && guest.until <= now { vacate(listener, mut table, move guest) }",
                 """if guest.closing && guest.until <= now {
                table.timers[i] = now
                vacate(listener, mut table, move guest)
            }""")
    src = change(src, "            guest.previous_eof = table.eof_at[place]", """            guest.prior_start = table.starts[place]
            guest.prior_limit = table.limits[place]
            guest.prior_timer = table.timers[place]
            table.timers[place] = 0
            guest.previous_eof = table.eof_at[place]""")
    path = root / "src/blood/shutdown.blood"
    path.write_text(change(path.read_text(), '        std.sys.Stdio.write_out("$probed $remote',
                           '''        let drain = guest.prior_start
        let limit = guest.prior_limit
        let timer = guest.prior_timer
        std.sys.Stdio.write_out("$drain $limit $timer $probed $remote'''))
    return src


diagnostic = vacant_probe.diagnostic


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    with patch.object(vacant_probe, "diagnostic", observe):
        vacant_probe.compile_host(parser.parse_args().binary, True, False)
