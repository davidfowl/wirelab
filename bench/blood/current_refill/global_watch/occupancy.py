"""Keep the number of empty seats next to each room's published timestamps."""
from argparse import ArgumentParser
from pathlib import Path
from unittest.mock import patch

from . import guard_park, prefix_mirror
from ..switch_build import change

ROOM = """
priv struct Published {
    seats: Vec<u64>,
    vacant: u64,
}

priv fn published(width: u64) -> Published {
    Published { seats: Vec.filled<u64>(width, 0), vacant: width }
}

priv fn publish(mut room: Published, place: u64, stamp: u64) {
    let old = room.seats[place]
    if old == 0 && stamp != 0 { room.vacant -= 1 }
    else if old != 0 && stamp == 0 { room.vacant += 1 }
    room.seats[place] = stamp
}

// Keep each lock through the next test. A vacancy suffices to stop.
priv fn packed(dir: view Directory) -> bool {
    dir.a.with { a => a.vacant == 0 && packed_b(dir) }
}

priv fn packed_b(dir: view Directory) -> bool {
    dir.b.with { b => b.vacant == 0 && packed_c(dir) }
}

priv fn packed_c(dir: view Directory) -> bool {
    dir.c.with { c => c.vacant == 0 && dir.d.with { d => d.vacant == 0 } }
}

"""


def count(src):
    src = change(src, "pub struct Directory {", ROOM + "pub struct Directory {")
    for k, width in zip("abcd", ("width", "if parts >= 2 { width } else { 0 }",
                                 "if parts == 4 { width } else { 0 }", "if parts == 4 { width } else { 0 }")):
        src = change(src, f"priv {k}: std.sync.Mutex<Vec<u64>>", f"priv {k}: std.sync.Mutex<Published>")
        src = change(src, f"{k}: std.sync.Mutex.new(Vec.filled<u64>({width}, 0))",
                     f"{k}: std.sync.Mutex.new(published({width}))")
        src = change(src, f"dir.{k}.with {{ xs => xs[place] = stamp }}",
                     f"dir.{k}.with {{ xs => publish(mut xs, place, stamp) }}")
    for args in ("a", "a, b", "a, b, c"):
        src = change(src, f"now, quiet, {args}) }}", f"now, quiet, {args}.seats) }}")
    src = change(src, "consider(mut pick, d,", "consider(mut pick, d.seats,")
    src = change(src, "choose(dir, now, 0).full", "packed(dir)")
    return change(src, "choose(dir, 0, 0).full", "packed(dir)")


def compile_host(out, example):
    original = prefix_mirror.skip
    with patch.object(prefix_mirror, "skip", lambda src: count(guard_park.park(original(src)))):
        prefix_mirror.compile_host(out, example)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--example", action="store_true")
    args = parser.parse_args()
    compile_host(args.binary, args.example)
