"""Rebuild the experimental listener with explicit unknown, empty and ready outcomes."""
from pathlib import Path
import sys
from unittest.mock import patch

from .. import build as trial

DECIDE = """priv fn pressure_hint(demand: Option<bool>, noticed: bool) -> (bool, bool) {
    match demand {
        .Some(waiting) => (waiting, !waiting && !noticed),
        .None => (false, false),
    }
}"""


def checked(source):
    change = trial.probe.change
    source = change(source, "priv fn make_room(", DECIDE + "\n\npriv fn make_room(")
    return change(source, """    if !eligible || !has_queued_peer(listener) {
        state.awaiting_arrival = eligible && !state.noticed""",
                  """    let demand: Option<bool> = if eligible {
        listener.socket.with { current =>
            if current is .None { Option<bool>.None }
            else {
                match (try queued(current)) {
                    .Ok(waiting) => .Some(waiting),
                    .Err(_) => .None,
                }
            }
        }
    } else { .None }
    let (waiting, arm) = pressure_hint(demand, state.noticed)
    if !waiting {
        state.awaiting_arrival = arm""")


def build(folder, name):
    original = trial.wakeup
    with patch.object(trial, "wakeup", lambda src: checked(original(src))):
        trial.build(folder, name)


if __name__ == "__main__":
    for name in sys.argv[2:]:
        build(Path(sys.argv[1]).resolve(), name)
