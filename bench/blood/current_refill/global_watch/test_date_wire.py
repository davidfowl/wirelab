"""Check Date on the wire and exercise a worker across cache transfers."""
from email.message import Message
from email.utils import formatdate
from unittest import TestCase

from . import calendar_cache, date_wire
from .test_calendar_cache import fixture, native, original


class WireDate(TestCase):
    def test_interval(self):
        for seconds in ([], [9], [12], [10, 10], [10, 11]):
            headers = Message()
            for second in seconds:
                headers["Date"] = formatdate(second, usegmt=True)
            with self.assertRaisesRegex(ValueError, "outside"):
                date_wire.check(11 * date_wire.NS - 1, 11 * date_wire.NS, headers)
        for second in (10, 11):
            headers = Message()
            headers["Date"] = formatdate(second, usegmt=True)
            date_wire.check(11 * date_wire.NS - 1, 11 * date_wire.NS, headers)
            with self.assertRaisesRegex(ValueError, "interval"):
                date_wire.check(1, 0, headers)

    def test_worker_transfer(self):
        # Use the two move expressions and emitted prefix encoder. The
        # socket, application and scheduler are outside this test.
        worker = calendar_cache.workers(original("shutdown"))
        checkout, = (line.strip().split(", used:")[0] for line in worker.splitlines()
                     if "calendar: std.mem.replace" in line)
        restore, = (line.strip() for line in worker.splitlines()
                    if "calendar = std.mem.replace(mut visit.calendar," in line)
        code = fixture().split('test "signed second"')[0]
        code = calendar_cache.change(code, "priv struct CalendarCache {",
                                     "priv struct CalendarCache {\n    formats: u64 = 0,")
        code = calendar_cache.change(code, "cache.line.clear()", "cache.formats += 1\n        cache.line.clear()")
        code += """
priv struct Visit {
    calendar: CalendarCache,
}

test "worker transfer" {
    let calendar = CalendarCache {}
    let output = std.bytes.Bytes.new()
    let previous = std.bytes.Bytes.new()
    for i in 0..3 {
        let visit = Visit { CHECKOUT }
        let sample = std.time.Timestamp { ns: if i < 2 { 1000000000 } else { 0 } }
        cached_start(mut visit.calendar, mut output, 200, false, sample)
        if i == 0 { previous.push_bytes(output.view_of()) }
        RESTORE
    }
    assert calendar.formats == 2
    assert !std.bytes.eq(output.view_of(), previous.view_of())
}
""".replace("CHECKOUT", checkout).replace("RESTORE", restore)
        result, log = native(code)
        self.assertEqual(result, 0, log)
        mutant = calendar_cache.change(code, restore, restore + "\n        calendar = CalendarCache {}")
        result, log = native(mutant)
        self.assertEqual(result, 1, log)
        self.assertIn("assert failed in wire:worker transfer", log)
