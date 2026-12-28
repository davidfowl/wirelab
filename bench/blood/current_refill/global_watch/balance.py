"""Measure a bounded accept deferral separately from the election fix."""
from ..switch_build import change


def balance(src):
    src = change(src, "priv struct History {", """priv struct History {
    loads: Vec<u64>,""")
    src = change(src, "new(History {})", "new(History { loads: Vec.filled<u64>(parts, 0) })")
    src = change(src, "            h.epoch += 1", """            h.loads[part] -= 1
            h.epoch += 1""")
    src = change(src, "group.with { dir => bump(dir) }", "group.with { dir => bump(dir, table.part) }")
    src = change(src, "priv fn bump(dir: view Directory) {\n    dir.history.with { h => h.epoch += 1 }",
                 """priv fn bump(dir: view Directory, part: u64) {
    dir.history.with { h =>
        h.loads[part] += 1
        h.epoch += 1
    }""")
    src = change(src, "    rearm: u64 = 0,", "    rearm: u64 = 0,\n    deferred: bool = false,")
    src = change(src, "    accept_some(listener, options, mut state, ACCEPT_BATCH)", """    if !state.deferred && (listener.room.table.with { table => ahead(table) }) {
        state.deferred = true
        state.rearm = std.sys.Clock.now() + 1000000
        return
    }
    state.deferred = false
    accept_some(listener, options, mut state, ACCEPT_BATCH)""")
    return src + """
priv fn uneven(dir: view Directory, part: u64) -> bool {
    dir.history.with { h =>
        for i in 0..h.loads.len() {
            if h.loads[part] >= h.loads[i] + 4 { return true }
        }
        false
    }
}

priv fn ahead(table: view Table) -> bool {
    let .Some(group) = table.group else { return false }
    let part = table.part
    group.with { dir => uneven(dir, part) }
}
"""
