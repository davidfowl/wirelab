"""Offer the existing watch once after collecting a batch of quick jobs."""
from ..switch_build import change


def room(src):
    src = change(src, "    due: Vec<Guest>,", """    due: Vec<Guest>,
    assist: bool = false,""")
    return change(src, "    state.events.clear()\n    clients", """    state.assist = most == NEVER && state.due.len() >= 8
    state.events.clear()
    clients""")


def workers(src):
    return change(src, """                set_aside(listener, move state, std.sys.Clock.now())
                if !quick && listener.room.free.load(.SeqCst) > 0 { send_job(listener, .Look) }""",
                  """                let offer = !quick || state.assist
                state.assist = false
                set_aside(listener, move state, std.sys.Clock.now())
                if offer && listener.room.free.load(.SeqCst) > 0 { send_job(listener, .Look) }""")
