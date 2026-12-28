"""Only consume a readiness report to retry an empty head read."""
from ..switch_build import change


def retry(src):
    start, rest = src.split("priv fn await_head(")
    head, tail = rest.split("priv const LARGE_REPLY_BYTES")
    head = change(head, "    let judged = seen", """    let judged = seen
    let retried = false""")
    head = change(head, "        forget_news(listener.room, place)\n", "")
    head = change(head, "            .None => break,", """            .None => {
                // put_back handles reports after this test. A stale
                // report costs at most one more read here.
                if retried || !take_news(listener.room, place) { break }
                retried = true
            },""")
    return start + "priv fn await_head(" + head + "priv const LARGE_REPLY_BYTES" + tail + """

priv fn take_news(room: view Room, place: u64) -> bool {
    room.table.with { table =>
        let ready = table.news[place]
        table.news[place] = false
        ready
    }
}
"""
