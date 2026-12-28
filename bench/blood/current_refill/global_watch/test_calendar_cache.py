"""Exercise the emitted Blood writer using explicit clock samples."""
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
import subprocess
from unittest import TestCase

from . import calendar_cache as candidate, test_turn
from .test_storage import native, original

SECOND = 1_000_000_000
MARCH = 1_709_251_200 * SECOND   # 2024-03-01 00:00 UTC
YEAR = 1_735_689_600 * SECOND    # 2025-01-01 00:00 UTC
SAMPLES = (0, 1, -1, -SECOND, -SECOND-1, 0, MARCH-1, MARCH, MARCH-1,
           MARCH+1, YEAR-1, YEAR, YEAR+SECOND-1, YEAR-1, 0)
function = test_turn.boundary.function


def sample(src, name):
    writer = function(src, name)
    writer = candidate.change(writer, ") needs { std.sys.Clock }", ", now: std.time.Timestamp)")
    return candidate.change(writer, "std.sys.Clock.wall()", "now")


def fixture(*, instrument=False):
    stock = original("reply")
    src = candidate.reply(stock)
    cache = src[src.index("priv struct CalendarCache"):src.index("priv fn format_date")]
    chunks = [function(stock, "pair"), sample(stock, "reply_start"), cache,
              function(src, "format_date"), sample(src, "cached_start")]
    rows = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", Path(__file__).with_name("CalendarCache.lean")],
        text=True).splitlines()
    if len(rows) != 14:
        raise ValueError("missing Lean cases")
    chunks.append('test "signed second" {')
    for row in rows:
        stamp, key = row.split()
        chunks.append(f"    assert wall_second({stamp}) == {key}")
    chunks.append("}")
    chunks.append("""test "response bytes" {
    let cache = CalendarCache {}
    let expected = std.bytes.Bytes.new()
    let actual = std.bytes.Bytes.new()""")
    for i, ns in enumerate(SAMPLES):
        code, close = (200, "false") if i % 2 == 0 else (404, "true")
        args = f"{code}, {close}, std.time.Timestamp {{ ns: {ns} }}"
        date = format_datetime(datetime.fromtimestamp(ns // SECOND, timezone.utc), usegmt=True)
        chunks += [f"    reply_start(mut expected, {args})",
                   f"    cached_start(mut cache, mut actual, {args})",
                   "    assert std.bytes.eq(expected.view_of(), actual.view_of())",
                   f'    assert std.bytes.eq(cache.line.view_of(), b"\\r\\nDate: {date}\\r\\n")',
                   '    actual.push_str("different body")']
    if instrument:
        count = 1 + sum(a // SECOND != b // SECOND for a, b in zip(SAMPLES, SAMPLES[1:]))
        chunks.append(f"    assert cache.formats == {count}")
    chunks.append("}")
    return "\n".join(chunks)


class CalendarCache(TestCase):
    def test_native(self):
        code = fixture()
        status, log = native(code)
        self.assertEqual(status, 0, log)
        self.assertIn("executed=2 passed=2", log)
        for old, new, failure in (
            ("cache.second != second", "cache.second < second", "response bytes"),
            ("cache.line.len() == 0 || ", "", "response bytes"),
            ("(ns + 1) / 1000000000 - 1", "ns / 1000000000", "signed second"),
        ):
            with self.subTest(change=new):
                status, log = native(candidate.change(code, old, new))
                self.assertEqual(status, 1, log)
                self.assertIn("assert failed in wire:" + failure, log)

    def test_worker_lifetime(self):
        src = candidate.workers(original("shutdown"))
        loop = src.split("priv fn room_workers<")[1].split("priv fn start_watch")[0]
        self.assertEqual(src.count("budget, move guest, mut calendar)"), 2)
        self.assertLess(loop.index("let calendar ="), loop.index("while true"))
        visit = src.split("priv fn visit_guest<")[1].split("priv fn Acceptor.retire")[0]
        sequence = ["calendar: std.mem.replace(mut calendar,", "serve_application(",
                    "calendar = std.mem.replace(mut visit.calendar,", "leave_nest(mut visit)"]
        self.assertEqual(sequence, sorted(sequence, key=visit.index))
        room = candidate.room(candidate.build.candidate(original("room")))
        self.assertEqual(room.count("calendar: CalendarCache"), 1)
        self.assertIn("if count - start > 16", room)

    def test_format_count(self):
        # Exact output alone passes even if a change silently disables reuse.
        code = fixture(instrument=True)
        code = candidate.change(code, "priv struct CalendarCache {", """priv struct CalendarCache {
    formats: u64 = 0,""")
        code = candidate.change(code, "cache.line.clear()", """cache.formats += 1
        cache.line.clear()""")
        status, log = native(code)
        self.assertEqual(status, 0, log)
        changed = candidate.change(code, "cache.line.len() == 0 ||", "true ||")
        status, log = native(changed)
        self.assertEqual(status, 1, log)
        self.assertIn("assert failed in wire:response bytes", log)

    def test_writers(self):
        src = candidate.application(original("application"))
        self.assertIn("encode_response(mut visit.calendar,", src)
        self.assertEqual(function(src, "encode_response").count("encode_dated(mut cache,"), 2)
        self.assertIn("cached_start(mut cache,", function(src, "encode_dated"))
        writer = candidate.reply(original("reply"))
        start = function(writer, "cached_start")
        self.assertEqual(start.count("std.sys.Clock.wall()"), 1)
        self.assertLess(start.index("if code == 200"), start.index("std.sys.Clock.wall()"))
        self.assertLess(start.index("std.sys.Clock.wall()"), start.index("if close"))
        self.assertIn("format_date(mut cache.line, sample)", function(writer, "append_date"))
