"""Start confirmation at 925 ms, without adding a whole extra poll interval."""
from argparse import ArgumentParser
from pathlib import Path

from . import spacing

PINS = {"edge": "2c1162b0de256085bca02fd402dabc25edb97f5d6c889cff1de9357c438ab70e",
        "coarse": "27c68185e705cf86cb261b1771f9c8fa1fbb6efaa7952cde28c253c1db2dd636"}

change = spacing.seat.change


def candidate(room, align):
    room = change(spacing.candidate(room), "now - since < 600000000", "now - since < 925000000")
    if not align:
        return room
    room = change(room, "let (eligible, observed) = listener.room.table.with { table =>\n"
                        "        (idle_count(table, now, quiet, moved), table.departures)",
                  """let (eligible, observed, delay) = listener.room.table.with { table =>
        let (count, wait) = idle_count(table, now, quiet, moved)
        (count, table.departures, wait)""")
    room = change(room, "state.noticed = false\n        state.crowd = now + CROWD_INTERVAL_NS",
                  "state.noticed = false\n        state.crowd = now + delay")
    room = change(room, "priv fn idle_count(table: view Table, now: u64, quiet: u64, moved: u64) -> u64",
                  "priv fn idle_count(table: view Table, now: u64, quiet: u64, moved: u64) -> (u64, u64)")
    return change(room, """    if count != 0 && protected_wait(since, moved, now) { return 0 }
    count""", """    if count != 0 && protected_wait(since, moved, now) {
        return (0, next_idle_check(now - since))
    }
    (count, CROWD_INTERVAL_NS)
}

priv fn next_idle_check(age: u64) -> u64 {
    if age >= 925000000 { return CROWD_INTERVAL_NS }
    let left = 925000000 - age
    if left < CROWD_INTERVAL_NS { left } else { CROWD_INTERVAL_NS }""")


def build(folder):
    spacing.build_variants(folder, PINS, lambda name, text: candidate(text, name == "edge"))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    build(parser.parse_args().folder.resolve())
