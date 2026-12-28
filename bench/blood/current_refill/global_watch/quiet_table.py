"""Suppress repeated pressure scans only on a grouped watch without a candidate."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import build
from ..switch_build import change

STAMP = "if guest.closing || guest.upload is .Some(_) || guest.head.len() != 0 { NEVER } else { guest.since }"
RULES = """
priv fn probe_table(grouped: bool, before: u64) -> bool {
    !grouped || before != 0
}

priv fn wake_table(grouped: bool, full: bool, before: u64, after: u64) -> bool {
    grouped && full && before == 0 && after != 0
}
"""


def quiet(src):
    src = change(src, "priv struct Table {", "priv struct Table {\n    candidates: u64 = 0,")
    src = change(src, "    let stamp = " + STAMP, """    let stamp = candidate_stamp(guest)
    if stamp != NEVER { table.candidates += 1 }""")
    src = change(src, "    if table.seats[place] is .Some(_) { publish_slot(table, place, NEVER) }",
                 """    if table.seats[place] is .Some(guest) {
        if candidate_stamp(guest) != NEVER { table.candidates -= 1 }
        publish_slot(table, place, NEVER)
    }""")
    src = change(src, "            let early = guest.until < table.next",
                 """            let before = table.candidates
            let early = guest.until < table.next""")
    src = change(src, "            (Option<Guest>.None, early || more || table.ending ||",
                 """            let resumed = wake_table(table.group is .Some(_), full, before, table.candidates)
            (Option<Guest>.None, resumed || early || more || table.ending ||""")
    src = change(src, "    let (next, full) = check_clock(", "    let (next, full, probe) = check_clock(")
    src = change(src, "    if full && now >= state.crowd {", "    if full && probe && now >= state.crowd {")
    src = change(src, "    if crowded && !handed && state.crowd < until {",
                 "    if crowded && probe && !handed && state.crowd < until {")
    signature, = (s for s in src.splitlines() if s.startswith("priv fn check_clock("))
    src = change(src, signature, change(signature, "(u64, bool)", "(u64, bool, bool)"))
    src = change(src, "        (table.next, table.vacant.len() == 0)",
                 """        let probe = probe_table(table.group is .Some(_), table.candidates)
        (table.next, table.vacant.len() == 0, probe)""")
    return src + "\npriv fn candidate_stamp(guest: Guest) -> u64 {\n    " + STAMP + "\n}\n" + RULES


def omit_ring(src):
    mutant = change(quiet(src), "resumed || early || more", "early || more")
    return change(mutant, "let resumed = wake_table", "let _resumed = wake_table")


def compile_host(out, example, sweep=False, negative=False):
    original = build.candidate
    variant = omit_ring if negative else quiet
    with patch.object(build, "candidate", lambda *a: variant(original(*a))):
        build.build(out.resolve(), guarded=True, public=example, sweep=sweep)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--public", action="store_true")
    mode.add_argument("--sweep", action="store_true")
    mode.add_argument("--without-ring", action="store_true", help="negative public wake control")
    args = parser.parse_args()
    compile_host(args.out, args.public or args.without_ring, args.sweep, args.without_ring)
