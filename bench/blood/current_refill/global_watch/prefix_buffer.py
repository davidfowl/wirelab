"""Bound the receive allocation kept across partial heads by worker count."""
from ..switch_build import change
from .scratch import worker_spare


def room(src):
    return change(src, "priv linear struct Visit {", """priv linear struct Visit {
    cleared: std.bytes.Bytes = std.bytes.Bytes.new(),""")


def idle(src):
    return change(src, "        visit.head.push_bytes(rx.view_of())\n        // Only",
                  """        park_prefix(mut visit.head, mut rx, mut visit.cleared)
        // Only""") + """

priv fn park_prefix(mut head: std.bytes.Bytes, mut rx: std.bytes.Bytes, mut cleared: std.bytes.Bytes) {
    head.push_bytes(rx.view_of())
    if rx.cap() <= IO_BLOCK_BYTES * 2 {
        rx.clear()
        std.mem.swap(mut rx, mut cleared)
    }
}
"""


def workers(src):
    return worker_spare(src, """    if guest.upload is .None { resume_prefix(mut guest.head, mut spare) }
    let visit = Visit {""", """    leave_nest(mut visit)
    if visit.parked && visit.upload is .None && visit.cleared.cap() > 0 {
        std.mem.swap(mut visit.cleared, mut spare)
    }""") + """

priv fn fits_prefix(length: u64, capacity: u64) -> bool {
    length > 0 && capacity > IO_BLOCK_BYTES && length <= capacity - IO_BLOCK_BYTES
}

priv fn resume_prefix(mut head: std.bytes.Bytes, mut spare: std.bytes.Bytes) {
    if fits_prefix(head.len(), spare.cap()) {
        spare.push_bytes(head.view_of())
        head = std.mem.replace<std.bytes.Bytes>(mut spare, std.bytes.Bytes.new())
    }
}
"""
