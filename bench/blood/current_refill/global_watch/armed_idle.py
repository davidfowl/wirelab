"""Arm a single local notification when a full grouped watch omits its pressure timer."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import prefix_mirror, quiet_table, reply_spare
from ..switch_build import change


def armed(src):
    # Combine the local count with the existing prefix mirror rule.
    # Entering service already published NEVER for a nonempty head.
    src = quiet_table.quiet(src)
    src = change(src, "    publish_slot(table, place, stamp)",
                 "    if guest.head.len() == 0 { publish_slot(table, place, stamp) }")
    src = change(src, "        publish_slot(table, place, NEVER)",
                 "        if guest.head.len() == 0 { publish_slot(table, place, NEVER) }")
    src = change(src, "    candidates: u64 = 0,", """    candidates: u64 = 0,
    awaiting_idle: bool = false,""")
    src = change(src, """        let probe = probe_table(table.group is .Some(_), table.candidates)
        (table.next, table.vacant.len() == 0, probe)""",
                 """        let full = table.vacant.len() == 0
        table.awaiting_idle = full && !probe_table(table.group is .Some(_), table.candidates)
        (table.next, full, !table.awaiting_idle)""")
    src = change(src, """            let resumed = wake_table(table.group is .Some(_), full, before, table.candidates)""",
                 """            let resumed = table.awaiting_idle && table.candidates > before
            if resumed { table.awaiting_idle = false }""")
    return change(src, """
priv fn wake_table(grouped: bool, full: bool, before: u64, after: u64) -> bool {
    grouped && full && before == 0 && after != 0
}
""", "")


def compile_host(binary, example):
    with patch.object(prefix_mirror, "skip", armed):
        reply_spare.compile_host(binary, example)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    compile_host(args.binary, args.example)
