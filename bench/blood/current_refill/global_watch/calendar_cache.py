"""Keep only a formatted Date line on each worker of the 16-event experiment."""
from argparse import ArgumentParser
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import batch, build
from ..switch_build import change


CACHE = """
priv struct CalendarCache {
    second: i64 = 0,
    line: std.bytes.Bytes = std.bytes.Bytes.new(),
}

// Signed division truncates towards zero. Add one before dividing
// negative timestamps so even the smallest signed value is safe.
priv fn wall_second(ns: i64) -> i64 {
    if ns < 0 { (ns + 1) / 1000000000 - 1 } else { ns / 1000000000 }
}

priv fn append_date(mut out: std.bytes.Bytes, mut cache: CalendarCache, sample: std.time.Timestamp) {
    let second = wall_second(sample.ns)
    if cache.line.len() == 0 || cache.second != second {
        cache.line.clear()
        format_date(mut cache.line, sample)
        cache.second = second
    }
    out.push_bytes(cache.line.view_of())
}
"""


def reply(src):
    # Extract only the Date line. Preserve direct formatting for callers
    # outside the response encoder and use the same formatter on a miss.
    start = src.index("priv fn reply_start(")
    stop = src.index("\n}", start) + 2
    original = src[start:stop]
    body = original[original.index("    let dt = "):original.index("    if close")]
    formatter = "priv fn format_date(mut out: std.bytes.Bytes, sample: std.time.Timestamp) {\n"
    formatter += change(body, "std.sys.Clock.wall()", "sample") + "}\n"
    plain = change(original, body, "    format_date(mut out, std.sys.Clock.wall())\n")
    cached = change(original, "fn reply_start(", "fn cached_start(mut cache: CalendarCache, ")
    cached = change(cached, body, "    append_date(mut out, mut cache, std.sys.Clock.wall())\n")
    return change(src, original, plain + "\n" + CACHE + "\n" + formatter + "\n" + cached)


def application(src):
    # Keep encode_with as a fresh-cache entry point for the existing
    # representation tests. Both ordinary and shared bodies use the worker.
    signature, = (line for line in src.splitlines() if line.startswith("priv fn encode_with("))
    wrapper = signature + """
    let cache = CalendarCache {}
    encode_dated(mut cache, mut tx, mut tail, res, body, head, close, nominated, willing, protocol)
}
"""
    src = change(src, signature, wrapper + "\n" + change(
        signature, "fn encode_with(", "fn encode_dated(mut cache: CalendarCache, "))
    src = change(src, "priv fn encode_response(", "priv fn encode_response(mut cache: CalendarCache, ")
    src = change(src, "let encoded = encode_response(", "let encoded = encode_response(mut visit.calendar, ")
    for body in ("bytes", "res.body"):
        args = "mut tx, mut tail, res, " + body + ".view_of()"
        src = change(src, "encode_with(" + args, "encode_dated(mut cache, " + args)
    return change(src, "reply_start(mut tx, code,", "cached_start(mut cache, mut tx, code,")


def workers(src):
    call = "visit_guest(listener, options, app, control, budget, move guest)"
    for prefix in ("    if guest.upload is .Some(_) { " + call, "    if index == 0 { start_watch(listener, options) }"):
        src = change(src, prefix, "    let calendar = CalendarCache {}\n" + prefix)
    start, visit = src.split("priv fn visit_guest<")
    if start.count(call) != 2:
        raise ValueError("worker and cleanup expected")
    start = start.replace(call, call[:-1] + ", mut calendar)")
    visit = change(visit, "move guest: Guest)", "move guest: Guest, mut calendar: CalendarCache)")
    visit = change(visit, "let visit = Visit { used:", """let visit = Visit {
        calendar: std.mem.replace(mut calendar, CalendarCache {}), used:""")
    visit = change(visit, "    leave_nest(mut visit)", """    calendar = std.mem.replace(mut visit.calendar, CalendarCache {})
    leave_nest(mut visit)""")
    return start + "priv fn visit_guest<" + visit


def room(src):
    return change(batch.batch(src), "priv linear struct Visit {", """priv linear struct Visit {
    calendar: CalendarCache = CalendarCache {},""")


def compile_host(out, *, public=False, sweep=False):
    original = build.candidate
    with TemporaryDirectory() as tmp:
        # build.candidate runs after extraction and before any compiler call.
        def transform(src, first):
            for name, edit in (("reply", reply), ("application", application), ("shutdown", workers)):
                path = Path(tmp) / "src/blood" / (name + ".blood")
                path.write_text(edit(path.read_text()))
            return room(original(src, first))

        with patch.object(build, "TemporaryDirectory", return_value=nullcontext(tmp)), \
                patch.object(build, "candidate", transform):
            build.build(out.resolve(), guarded=True, public=public, sweep=sweep)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--public", action="store_true")
    mode.add_argument("--sweep", action="store_true")
    args = parser.parse_args()
    compile_host(args.out, public=args.public, sweep=args.sweep)
