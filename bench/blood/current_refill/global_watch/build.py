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


def example():
    src = change(adapter(), "app: Store", "app: wire.Projected<App>")
    src = change(src, "if capacity != 512", "if capacity != 8 && capacity != 24 && capacity != 512")
    return change(src, "let app = open_store()\n        defer close_store(move app)",
                  "let .Some(app) = wire.project(App {}, .None) else { return 2 }")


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


def extract(root):
    files = subprocess.check_output(["git", "archive", spacing.BASE, "*.blood"], cwd=spacing.ROOT)
    subprocess.run(["tar", "-xC", root], input=files, check=True)


def build(out, *, check=False, first=False, balanced=False, delayed=False,
          small=False, native_read=False, guarded=False, public=False, news=False, paced=False,
          incoming=False, scratch=False, sweep=False, assist=False, marked=False, aligned=False, floating=False,
          pressure=False, partial=False):
    if (marked or aligned) and (not public or sum((marked, aligned, paced)) != 1):
        raise ValueError("choose one public timing variant")
    if partial and scratch:
        raise ValueError("choose one receive buffer policy")
    if (partial or public or news or paced or incoming or scratch or sweep or assist or floating or pressure) and not guarded:
        raise ValueError("variant requires guarded listener")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        extract(root)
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
        if partial:
            from . import prefix_buffer
            text = prefix_buffer.room(text)
        if pressure:
            from .pressure import reuse
            text = reuse(text)
        if paced:
            from .pace import pace
            text = pace(text)
        if aligned:
            from .pace import align
            text = align(text)
        if assist:
            from .assist import room as mark_batch, workers as offer
            text = mark_batch(text)
            shutdown = root / "src/blood/shutdown.blood"
            shutdown.write_text(offer(shutdown.read_text()))
        if floating:
            from . import floating as floating_workers
            text = floating_workers.room(text)
            shutdown = root / "src/blood/shutdown.blood"
            shutdown.write_text(floating_workers.workers(shutdown.read_text()))
        if marked:
            from .marks import marks, output
            text = marks(root, text)
        room.write_text(text)
        idle = root / "src/blood/idle.blood"
        text = change(idle.read_text(), "let observed = listener.room.table.with { table => table.departures }",
                      "let (observed, epoch) = listener.room.table.with { table => (table.departures, observed_epoch(table)) }")
        text = change(text, "        let (_, won) = listener.claim.compare_exchange",
                      "        if !may_offer(table, stamp, epoch, index) { return false }\n        let (_, won) = listener.claim.compare_exchange")
        if small:
            from .compact import compact
            text = compact(text)
        if news:
            from .news import retry
            text = retry(text)
        if native_read:
            from .direct import direct
            text = direct(text)
        if scratch or partial:
            if partial:
                from .prefix_buffer import idle as save, workers
            else:
                from .scratch import idle as save, workers
            text = save(text)
            shutdown = root / "src/blood/shutdown.blood"
            shutdown.write_text(workers(shutdown.read_text()))
        idle.write_text(text)
        if incoming:
            from .incoming import defer_request
            application = root / "src/blood/application.blood"
            application.write_text(defer_request(application.read_text()))
        app = root / ("examples/blood" if public else "comparison/boundary/blood")
        main = app / "main.blood"
        prefix, _ = main.read_text().split("pub fn main()")
        if public:
            # No per-address limit in the shared-listener experiment.
            prefix, _ = prefix.split("// Blood 0.0.19 exposes")
            main.write_text(prefix + (output(example()) if marked else example()))
        elif floating:
            main.write_text(prefix + floating_workers.host(adapter()))
        elif sweep:
            from .pool import pool
            main.write_text(prefix + pool(adapter()))
        else:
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
    variant.add_argument("--aligned", action="store_true", help="time protected and confirmation polls")
    variant.add_argument("--marked", action="store_true", help="trace guarded example elections")
    variant.add_argument("--paced", action="store_true", help="guarded example with fewer idle scans")
    variant.add_argument("--assist", action="store_true", help="offer a busy watch once")
    variant.add_argument("--sweep", action="store_true", help="vary workers per watch")
    variant.add_argument("--scratch", action="store_true", help="worker-owned empty receive buffer")
    variant.add_argument("--partial", action="store_true", help="worker buffer for partial heads")
    variant.add_argument("--partial-example", action="store_true", help="same buffer with public handler")
    variant.add_argument("--incoming", action="store_true", help="construct only after await_head")
    variant.add_argument("--news", action="store_true", help="guarded with one read retry")
    variant.add_argument("--example", action="store_true", help="guarded listener with public handler")
    variant.add_argument("--guarded", action="store_true")
    variant.add_argument("--probe-libc", action="store_true", help="negative control, expect .Ffi rejection")
    args = parser.parse_args()
    build(args.out.resolve(), check=args.check or args.probe_libc, first=args.first,
          balanced=args.balanced, delayed=args.delayed, small=args.small,
          native_read=args.probe_libc, guarded=any((args.guarded, args.example, args.marked, args.aligned, args.news,
                                                     args.paced, args.incoming, args.scratch, args.partial, args.partial_example, args.sweep, args.assist)),
          public=args.example or args.partial_example or args.paced or args.marked or args.aligned,
          partial=args.partial or args.partial_example,
          marked=args.marked, aligned=args.aligned, news=args.news, paced=args.paced,
          incoming=args.incoming, scratch=args.scratch, sweep=args.sweep, assist=args.assist)
