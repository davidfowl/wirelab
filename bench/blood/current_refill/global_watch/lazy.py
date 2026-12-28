"""Delay publishing idle stamps until a partition first fills."""
from ..switch_build import change


def lazy(src):
    src = change(src, "priv struct Table {", """priv struct Table {
    published: bool = false,""")
    src = change(src, """    let stamp = if guest.closing || guest.upload is .Some(_) || guest.head.len() != 0 { NEVER } else { guest.since }
    publish_slot(table, place, stamp)""", """    if table.published { publish_slot(table, place, idle_stamp(guest)) }""")
    src = change(src, "if table.seats[place] is .Some(_) { publish_slot", "if table.published && table.seats[place] is .Some(_) { publish_slot")
    src = change(src, "            filled_slot(table)", """            filled_slot(table)
            if !table.published && table.vacant.len() == 0 && watched is .Ok(_) {
                first_full(mut table, place)
            }""")
    return src + """
priv fn idle_stamp(guest: Guest) -> u64 {
    if guest.closing || guest.upload is .Some(_) || guest.head.len() != 0 { NEVER } else { guest.since }
}

// A single watch admits into this partition. Keep the new slot at
// zero until sit publishes it. An absent incumbent is with a worker.
priv fn first_full(mut table: Table, last: u64) {
    for i in 0..table.seats.len() {
        if i != last {
            let stamp = if table.seats[i] is .Some(guest) { idle_stamp(guest) } else { NEVER }
            publish_slot(table, i, stamp)
        }
    }
    table.published = true
}
"""
