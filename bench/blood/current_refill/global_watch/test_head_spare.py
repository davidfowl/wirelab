"""Run the new backup and park functions in native Blood with Lean cases."""
from pathlib import Path
import subprocess
import unittest

from . import head_spare as spare, reply_spare, test_storage
from ..switch_build import change

HERE = Path(__file__).parent
CHECK = """
priv struct Visit { head: std.bytes.Bytes = std.bytes.Bytes.new() }

priv fn check_saved(n: u64, tail: u64, remaining: u64, size: u64) {
    // On a normal return even an oversized buffer stays with the
    // worker until finish_head. A parked move cannot test this path.
    let normal = std.bytes.Bytes.with_capacity(n)
    normal.push_str("used")
    finish_head(mut normal)
    assert normal.len() == 0 && normal.cap() == remaining
    let head = std.bytes.Bytes.with_capacity(n)
    let first = std.bytes.Bytes.new()
    first.push_str("ABCD")
    backup_request(mut head, first)
    assert head.cap() == n
    let visit = Visit {}
    let current = std.bytes.Bytes.new()
    for _ in 0..tail { current.push_byte(69) }
    keep_request(mut visit, mut head, 2, current)
    finish_head(mut head)
    assert head.cap() == remaining && head.len() == 0
    head.push_str("another guest")
    assert visit.head.len() == size
    assert std.bytes.eq(visit.head.view_range(0, 2), b"AB")
    assert std.bytes.eq(visit.head.view_range(2, size), current.view_of())
}

priv fn growth(reuse: bool) -> u64 {
    let head = std.bytes.Bytes.new()
    let grows: u64 = 0
    let rx = std.bytes.Bytes.new()
    for i in 0..40 {
        rx.clear()
        rx.push_str("GET / HTTP/1.1\\r\\nHost: example.org\\r\\n\\r\\n")
        if i % 2 == 0 { rx.push_byte(71) }
        assert head.len() == 0
        let before = head.cap()
        backup_request(mut head, rx)
        if head.cap() > before { grows += 1 }
        assert std.bytes.eq(head.view_of(), rx.view_of())
        if reuse { finish_head(mut head) } else { head = std.bytes.Bytes.new() }
    }
    grows
}

test "worker backup" {
    assert growth(false) == 40
    assert growth(true) == 1
"""


def code():
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "HeadSpare.lean"],
                                   text=True).splitlines()
    if len(rows) != 15:
        raise ValueError("missing transitions")
    src = spare.idle(test_storage.original("idle"))
    keep = test_storage.test_turn.boundary.function(src, "keep_request")
    cases = "".join("    check_saved(" + ", ".join(row.split()) + ")\n" for row in rows)
    return spare.CLEAN + keep + "\n" + CHECK + cases + "}\n"


class HeadSpare(unittest.TestCase):
    def test_ownership(self):
        src = code()
        status, log = test_storage.native(src)
        self.assertEqual(status, 0, log)
        for a, b in (("head.truncate(taken)", "head.truncate(taken + 1)"),
                     ("head.cap() <= MAX_HEAD_SPARE", "head.cap() < MAX_HEAD_SPARE"),
                     ("head.cap() > MAX_HEAD_SPARE", "head.cap() > MAX_HEAD_SPARE + 1"),
                     ("visit.head.push_bytes(rx.view_of())", "visit.head.push_bytes(b\"\")")):
            with self.subTest(a=a):
                status, log = test_storage.native(change(src, a, b))
                self.assertEqual(status, 1, log)
                self.assertIn("wire:check_saved", log)

    def test_paths(self):
        app = spare.application(reply_spare.application(test_storage.original("application")))
        self.assertEqual(app.count("keep_request(mut visit, mut head, taken, rx)"), 5)
        self.assertNotIn("head.truncate(taken)", app)
        self.assertLess(app.index("backup_request(mut head, rx)"), app.index("let plan = SessionHead.read("))
        self.assertIn("mut visit, mut tx, mut head, pair, flush, mut exchange", app)
        workers = spare.workers(reply_spare.workers(test_storage.original("shutdown")))
        self.assertEqual(workers.count("let backup = std.bytes.Bytes.new()"), 2)
        self.assertEqual(workers.count("move guest, mut spare, mut backup)"), 2)
        self.assertIn("?? ()\n    finish_reply_buffer(mut spare)\n    finish_head(mut backup)", workers)

    def test_original_grades(self):
        from . import cutoff, test_close_paths, vacancy_gate
        from .. import dispatch

        rows = list(test_close_paths.orders(dict(head=vacancy_gate.HEAD)))
        self.assertEqual(len(rows), 24)
        self.assertEqual([sum(r["passed"] for r, _ in order)
                          for order in (rows[:12], rows[12:])], [4, 5])
        late, uncertain = [], []
        for r, traced in rows:
            if not traced or r["passed"]:
                continue
            _, lost = cutoff.inspect(r)
            if lost is not None:
                self.assertEqual(test_close_paths.classify(r), "no timely attempt")
                late.append(lost)
            else:
                self.assertEqual(test_close_paths.classify(r), ("reply verified", False, 2))
                uncertain.append(r["trace"])
        self.assertEqual(late, [32, 33, 38, 13, 30, 18])
        trace, = uncertain
        start = trace["waiter"]["start"]
        # EOF is read after verification, before reconnect returns.
        # Neither timestamp establishes which side of the deadline.
        first = min((c["verified"][-1]-start, c["replies"][-1]-start)
                    for c in trace["clients"] if c.get("announced"))
        self.assertEqual(first, (999154268, 1000048618))
        self.assertLess(first[0], dispatch.LIMIT)
        self.assertLess(dispatch.LIMIT, first[1])
        self.assertEqual(trace["waiter"]["received"]-start, 1000826016)

    def test_upload_clocks(self):
        import json
        from . import upload_clock
        slow = []
        for reverse in (False, True):
            path = HERE / ("head-clock-reverse.jsonl" if reverse else "head-clock.jsonl")
            for line, (n, delay) in zip(path.read_text().splitlines(), upload_clock.plan(reverse), strict=True):
                row = json.loads(line)
                index, longest, total, fresh, first, second = upload_clock.review(row, n, delay)
                if total >= 10**9:
                    slow.append((n, delay, index))
                    self.assertGreaterEqual(longest, 10**9)
                self.assertLessEqual(first, fresh)
                self.assertLess(fresh, 10**9)
                self.assertLess(second, 10**9)
        self.assertEqual(slow, [(2, 0, 130), (2, 300, 140), (4, 0, 130), (1, 0, 130)])
        row["connect"][-1][1] = row["get"][0][0] + 1
        with self.assertRaisesRegex(ValueError, "timeline"):
            upload_clock.review(row, n, delay)
