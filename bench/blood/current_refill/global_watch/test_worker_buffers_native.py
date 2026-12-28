"""Exercise all three worker buffers in the emitted package without a socket."""
from contextlib import nullcontext
from functools import partial
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import build, worker_buffers
from ..switch_build import change

CASES = r"""
namespace wire

priv fn enter_buffers(mut visit: Visit, mut rx: std.bytes.Bytes) {
    ENTER
}

priv fn finish_buffers(mut visit: Visit, mut spare: std.bytes.Bytes, mut backup: std.bytes.Bytes, mut rx: std.bytes.Bytes) {
    FINISH
    assert rx.len() == 0 && rx.cap() <= 16384
    assert backup.len() == 0 && backup.cap() <= 512
    assert spare.len() == 0 && spare.cap() <= 512
}

test "worker buffers split" {
    provide { std.sys.Host } {
        let visit = Visit { used: 0, began: 1, since: 1, until: 5 }
        defer { let Visit { .. } = move visit }
        let rx = std.bytes.Bytes.new()
        let backup = std.bytes.Bytes.new()
        let spare = std.bytes.Bytes.new()
        let input: u64 = 0
        let heads: u64 = 0
        let replies: u64 = 0
        visit.head.push_str("G")
        for _ in 0..40 {
            // Count visits growing each buffer, not allocator calls.
            let before = rx.cap()
            let saved = backup.cap()
            let encoded = spare.cap()
            enter_buffers(mut visit, mut rx)
            rx.reserve(IO_BLOCK_BYTES)
            rx.push_bytes(b"ET /a HTTP/1.1\r\nHost: x\r\n\r\nG")
            backup_request(mut backup, rx)
            assert std.bytes.eq(backup.view_of(), b"GET /a HTTP/1.1\r\nHost: x\r\n\r\nG")
            visit.head.push_bytes(rx.view_range(rx.len() - 1, rx.len()))
            let res = Response { text: "one" }
            let tail = std.bytes.Bytes.new()
            assert encode_with(mut spare, mut tail, res, res.body.view_of(), false, false, false, false, "") is .Buffered
            assert std.bytes.eq(spare.view_range(spare.len() - 7, spare.len()), b"\r\n\r\none")
            if rx.cap() > before { input += 1 }
            if backup.cap() > saved { heads += 1 }
            if spare.cap() > encoded { replies += 1 }
            finish_buffers(mut visit, mut spare, mut backup, mut rx)
        }
        assert input == 1 && heads == 1 && replies == 1
        assert std.bytes.eq(visit.head.view_of(), b"G")
    }
}

test "worker buffers handoff" {
    let a = Visit { used: 0, began: 1, since: 1, until: 5 }
    let b = Visit { used: 0, began: 2, since: 2, until: 22 }
    defer { let Visit { .. } = move a }
    defer { let Visit { .. } = move b }
    let rx = std.bytes.Bytes.new()
    let backup = std.bytes.Bytes.new()
    let spare = std.bytes.Bytes.new()

    // A parks a partially sent closing reply and unparsed trailing input.
    let get = b"GET /a HTTP/1.1\r\nHost: x\r\n\r\n"
    let end = b"Connection: close\r\nContent-Length: 3\r\n\r\none"
    a.head.push_bytes(get)
    enter_buffers(mut a, mut rx)
    rx.push_bytes(b"GE")
    backup_request(mut backup, rx)
    rx.clear()
    rx.push_bytes(b"GE")
    provide { std.sys.Host } {
        let res = Response { text: "one" }
        let tail = std.bytes.Bytes.new()
        assert encode_with(mut spare, mut tail, res, res.body.view_of(), false, true, false, false, "") is .Buffered
    }
    assert std.bytes.eq(spare.view_range(spare.len() - end.len, spare.len()), end)
    let copy = std.bytes.Bytes.new()
    copy.push_bytes(spare.view_of())
    let reply = copy.view_of()
    let first = std.mem.replace<std.bytes.Bytes>(mut spare, std.bytes.Bytes.new())
    wait_to_send(mut a, 11, Unsent { first: move first, sent: 0, close: true, size: reply.len }, 3)
    keep_request(mut a, mut backup, get.len, rx)
    finish_buffers(mut a, mut spare, mut backup, mut rx)
    assert spare.cap() == 0 && backup.cap() > 0 && rx.cap() > 0

    // The same worker now sees B. Its admitted body and deadline stay on B.
    let post = b"POST /b HTTP/1.1\r\nHost: x\r\nContent-Length: 4\r\n\r\n"
    b.head.push_bytes(post)
    enter_buffers(mut b, mut rx)
    rx.push_bytes(b"ab")
    backup_request(mut backup, rx)
    rx.clear()
    rx.push_bytes(b"b")
    spare.push_bytes(b"other response")
    let data = std.bytes.Bytes.new()
    data.push_bytes(b"a")
    b.upload = .Some(Upload { cursor: InputCursor { chunked: false, left: 3, remaining: 0 }, data: move data, until: 22 })
    keep_request(mut b, mut backup, post.len, rx)
    finish_buffers(mut b, mut spare, mut backup, mut rx)

    // A different worker resumes A then B. Pending storage must move.
    let other = std.bytes.Bytes.with_capacity(512)
    enter_buffers(mut a, mut other)
    assert a.head.cap() == 0 && a.until == 11 && a.parked
    assert std.bytes.eq(other.view_range(0, get.len), get)
    assert std.bytes.eq(other.view_range(get.len, other.len()), b"GE")
    let (upload, unsent) = take_waiting(mut a)
    let .Some(rest) = move unsent else { assert false; return }
    assert upload is .None && rest.sent == 3 && rest.size == reply.len && rest.close
    assert std.bytes.eq(rest.first.view_of(), reply)
    finish_receive(mut other, mut a.head)
    enter_buffers(mut b, mut other)
    assert b.head.cap() == 0 && b.until == 22
    assert std.bytes.eq(other.view_range(0, post.len), post)
    assert std.bytes.eq(other.view_range(post.len, other.len()), b"b")
    let (waiting, sent) = take_waiting(mut b)
    let .Some(body) = move waiting else { assert false; return }
    assert sent is .None && body.cursor.left == 3 && body.until == 22
    assert std.bytes.eq(body.data.view_of(), b"a")
}

test "worker buffers bounds" {
    let visit = Visit { used: 0, began: 1, since: 1, until: 5 }
    defer { let Visit { .. } = move visit }
    for extra in 0..2 {
        let rx = std.bytes.Bytes.with_capacity(16384 + extra)
        let backup = std.bytes.Bytes.with_capacity(512 + extra)
        let spare = std.bytes.Bytes.with_capacity(512 + extra)
        finish_buffers(mut visit, mut spare, mut backup, mut rx)
        assert rx.cap() == if extra == 0 { 16384 } else { 0 }
        assert backup.cap() == if extra == 0 { 512 } else { 0 }
        assert spare.cap() == if extra == 0 { 512 } else { 0 }
    }
}
"""


def controls():
    # Compile all controls together. Each test changes one operation only.
    split, handoff, _ = CASES.split('test "worker buffers ')[1:]
    for buffer in ("rx", "backup", "spare"):
        finish = "finish_buffers(mut visit, mut spare, mut backup, mut rx)"
        cold = change(split, finish, finish + f"\n            {buffer} = std.bytes.Bytes.new()")
        yield buffer, cold
    yield "pending", change(handoff, "enter_buffers(mut a, mut other)",
                            "start_receive(mut other, mut a.head, false)")
    yield "tail", change(handoff, "keep_request(mut a,", "rx.clear()\n    keep_request(mut a,")
    yield "offset", change(handoff, "size: reply.len }, 3)", "size: reply.len }, 0)")


def run(root, match):
    return subprocess.run(["blood", "--db", root / "db", "test", "--engine", "native", "--release",
                           "-k", match], cwd=root / "src/blood", text=True, capture_output=True, timeout=140)


class WorkerBuffers(unittest.TestCase):
    def test_native(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(worker_buffers, "TemporaryDirectory", return_value=nullcontext(tmp)), \
                    patch.object(build, "build", partial(build.build, check=True)):
                worker_buffers.compile_host(root / "unused")
            pkg = root / "src/blood"
            workers = (pkg / "shutdown.blood").read_text()
            app = (pkg / "application.blood").read_text()
            self.assertEqual(workers.count("move guest, mut spare, mut backup, mut rx)"), 2)
            self.assertIn("guest.place, mut visit, mut spare, mut backup, mut rx,", workers)
            self.assertIn("mut visit, mut tx, mut head, mut rx, pair, flush, mut exchange", app)
            self.assertEqual(app.count("std.mem.replace<std.bytes.Bytes>(mut tx, std.bytes.Bytes.new())"), 4)
            self.assertLess(app.index("start_receive(mut rx"), app.index("take_waiting(mut visit)"))
            self.assertEqual(app.count("keep_request(mut visit, mut head, taken, rx)"), 5)
            start = app.index("let pending = visit.upload")
            enter = app[start:app.index("    let selection = Handler.projection(app)", start)]
            finish = workers[workers.index("finish_receive(mut rx, mut visit.head)"):workers.index("    leave_nest(mut visit)")]
            tests = CASES.replace("ENTER", enter).replace("FINISH", finish)
            path = pkg / "worker_buffers_tests.blood"
            path.write_text(tests)
            result = run(root, "worker buffers")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("passed=3", result.stdout + result.stderr)
            variants = dict(controls())
            path.write_text(tests + "".join(f'test "buffer control {name} {body}' for name, body in variants.items()))
            result = run(root, "buffer control")
            log = result.stdout + result.stderr
            self.assertEqual(result.returncode, 1, log)
            self.assertIn(f"failed={len(variants)}", log)
            self.assertEqual(log.count("40 != 1"), 3, log)
            for name in variants:
                self.assertIn(f"assert failed in wire:wire.buffer control {name} ", log)
