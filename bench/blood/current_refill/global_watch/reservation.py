"""Hold the last queued peer through the elected owner's final poll."""
from ..switch_build import change


def guard(src):
    src = change(src, "listener.room.table.with { table => try table.vacant.pop() }",
                 """listener.room.table.with { table =>
            if table.vacant.len() == 0 { return Option<u64>.None }
            if table.group is .Some(group) && !(group.with { dir => may_take(dir) }) {
                return Option<u64>.None
            }
            try table.vacant.pop()
        }""")
    return src + """
// A natural vacancy can appear after another watch reserves a
// retirement. Once this check succeeds the local mirror still has a
// zero until sit(), so no new full-listener election can succeed.
priv fn may_take(dir: view Directory) -> bool {
    dir.gate.with { turn => !turn.reserved }
}
"""
