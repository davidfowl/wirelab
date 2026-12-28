"""Build an isolated native Blood store, keeping the existing controls intact."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from .fixed import fix
from ..queue_build import HOST, spacing, switch
from ..switch_build import change

HERE = Path(__file__).parent


def adapter():
    src = change(HOST, "priv fn host(fd:", "priv fn host(group: view std.sync.Shared<wire.Directory>, part: u64, fd:")
    src = change(src, "budget.listen_on(move listener, options, app)",
                 "wire.listen_part(move listener, options, app, budget, group, part)")
    src = change(src, "        if fds.len() == 1 {", """        let group = wire.directory(capacity.to_u64(), fds.len())
        defer wire.close_directory(move group)
        if fds.len() == 1 {""")
    for part, arg in enumerate(["a", "b", "c"]):
        src = src.replace(f"host({arg},", f"host(group, {part}, {arg},")
    for part in (0, 1, 3):
        src = change(src, f"host(fds[{part}],", f"host(group, {part}, fds[{part}],")
    return src


def candidate(src, first=False):
    src = switch(src, same=True, trace=False)
    src = change(src, "priv struct Table {", """priv struct Table {
    group: Option<std.sync.Shared<Directory>> = .None,
    part: u64 = 0,""")
    src = change(src, "let Table { seats, strays, .. } = move table", """let Table { seats, strays, group, .. } = move table
    if move group is .Some(dir) { close_directory(move dir) }""")
    src = change(src, "    if guest.until < table.next {", """    let stamp = if guest.closing || guest.upload is .Some(_) || guest.head.len() != 0 { NEVER } else { guest.since }
    publish_slot(table, place, stamp)
    if guest.until < table.next {""")
    src = change(src, "    std.mem.replace(mut table.seats[place], .None)",
                 """    if table.seats[place] is .Some(_) { publish_slot(table, place, NEVER) }
    std.mem.replace(mut table.seats[place], .None)""")
    src = change(src, "    table.departures += 1", """    table.departures += 1
    publish_slot(table, place, 0)""")
    src = change(src, "    let moved = listener.moved.load(.SeqCst)", """    if (listener.room.table.with { table => table.group is .Some(_) }) {
        grouped_room(listener, options, control, mut state, now)
        return
    }
    let moved = listener.moved.load(.SeqCst)""")
    src = change(src, "            table.news[place] = false\n            table.space[place] = false\n            if watched",
                 "            filled_slot(table)\n            table.news[place] = false\n            table.space[place] = false\n            if watched")
    directory = (HERE/"directory.blood.in").read_text()
    return src + "\n" + (directory if first else fix(directory))


def build(out, *, check=False, first=False, balanced=False, delayed=False,
          small=False, native_read=False, guarded=False):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        files = subprocess.check_output(["git", "archive", spacing.BASE, "*.blood"], cwd=spacing.ROOT)
        subprocess.run(["tar", "-xC", root], input=files, check=True)
        room = root / "src/blood/room.blood"
        text = candidate(room.read_text(), first)
        if balanced or delayed or small or native_read or guarded:
            from .balance import balance
            text = balance(text)
        if delayed:
            from .lazy import lazy
            text = lazy(text)
        if guarded:
            from .reservation import guard
            text = guard(text)
        room.write_text(text)
        idle = root / "src/blood/idle.blood"
        text = change(idle.read_text(), "let observed = listener.room.table.with { table => table.departures }",
                      "let (observed, epoch) = listener.room.table.with { table => (table.departures, observed_epoch(table)) }")
        text = change(text, "        let (_, won) = listener.claim.compare_exchange",
                      "        if !may_offer(table, stamp, epoch, index) { return false }\n        let (_, won) = listener.claim.compare_exchange")
        if small:
            from .compact import compact
            text = compact(text)
        if native_read:
            from .direct import direct
            text = direct(text)
        idle.write_text(text)
        app = root / "comparison/boundary/blood"
        main = app / "main.blood"
        prefix, _ = main.read_text().split("pub fn main()")
        main.write_text(prefix + adapter())
        db = root / "db"
        db.mkdir()
        for args in (["check"], ["lint"], ["build", "-o", out]):
            subprocess.run(["blood", "--db", db, *args], cwd=app, check=True)
            if check:
                return
        print(sha256(out.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--check", action="store_true")
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--first", action="store_true")
    variant.add_argument("--balanced", action="store_true")
    variant.add_argument("--delayed", action="store_true")
    variant.add_argument("--small", action="store_true")
    variant.add_argument("--guarded", action="store_true")
    variant.add_argument("--probe-libc", action="store_true", help="negative control, expect .Ffi rejection")
    args = parser.parse_args()
    build(args.out.resolve(), check=args.check or args.probe_libc, first=args.first,
          balanced=args.balanced, delayed=args.delayed, small=args.small,
          native_read=args.probe_libc, guarded=args.guarded)
