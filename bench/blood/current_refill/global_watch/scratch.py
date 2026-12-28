"""Retain an empty receive allocation at the worker, never at each seat."""
from ..switch_build import change


def idle(src):
    return change(src, """    } else if served { visit.since = std.sys.Clock.now() }
    visit.until = until""", """    } else {
        if served { visit.since = std.sys.Clock.now() }
        if rx.cap() <= IO_BLOCK_BYTES {
            visit.head = std.mem.replace<std.bytes.Bytes>(mut rx, std.bytes.Bytes.new())
        }
    }
    visit.until = until""")


def workers(src):
    call = "visit_guest(listener, options, app, control, budget, move guest)"
    src = change(src, "    if guest.upload is .Some(_) { " + call,
                 "    let spare = std.bytes.Bytes.new()\n    if guest.upload is .Some(_) { " + call)
    src = change(src, "    if index == 0 { start_watch(listener, options) }", """    let spare = std.bytes.Bytes.new()
    if index == 0 { start_watch(listener, options) }""")
    if src.count(call) != 2:
        raise ValueError("expected worker and cleanup calls")
    src = src.replace(call, call[:-1] + ", mut spare)")
    start, rest = src.split("priv fn visit_guest<")
    visit, end = rest.split("priv fn Acceptor.retire(")
    visit = change(visit, "move guest: Guest)", "move guest: Guest, mut spare: std.bytes.Bytes)")
    visit = change(visit, "    let visit = Visit {", """    if guest.head.len() == 0 && guest.upload is .None {
        guest.head = std.mem.replace<std.bytes.Bytes>(mut spare, std.bytes.Bytes.new())
    }
    let visit = Visit {""")
    visit = change(visit, "    leave_nest(mut visit)", """    leave_nest(mut visit)
    if visit.parked && visit.upload is .None && reusable(visit.head.len(), visit.head.cap()) {
        spare = std.mem.replace<std.bytes.Bytes>(mut visit.head, std.bytes.Bytes.new())
    }""")
    return start + "priv fn visit_guest<" + visit + "priv fn Acceptor.retire(" + end + """

priv fn reusable(length: u64, capacity: u64) -> bool {
    length == 0 && capacity > 0 && capacity <= IO_BLOCK_BYTES
}
"""
