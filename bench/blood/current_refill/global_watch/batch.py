"""Try one room lock for up to 16 quick events in a disposable Blood build.

Preserve reverse poll order and call() on every peer event, including
closing peers. No worker owns the watch while another processes its
events. Other workers must still be able to return sockets between
groups. Keep the slow-handler handoff exactly as in the guard.
"""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch
from . import build


def batch(src):
    return build.change(src, """    let count = state.events.len()
    for n in 0..count {""", """    let count = state.events.len()
    if most == NEVER {
        let start: u64 = 0
        while start < count {
            let end = if count - start > 16 { start + 16 } else { count }
            listener.room.table.with { table =>
                for n in start..end {
                    let i = count - 1 - n
                    let event = state.events[i]
                    let place = event.token.raw
                    if place == LISTENER_TOKEN { clients = true }
                    else if place < listener.connections {
                        let ended = event.hangup || event.error
                        let called = call(listener, mut table, place, event.readable || ended, event.writable || ended)
                        if move called is .Some(guest) { state.due.push_linear(move guest) }
                    }
                }
            }
            start = end
        }
        state.events.clear()
        return clients
    }
    for n in 0..count {""")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    original = build.candidate
    with patch.object(build, "candidate", lambda *a: batch(original(*a))):
        build.build(args.out.resolve(), guarded=True)
