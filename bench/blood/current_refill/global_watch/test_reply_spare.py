"""Run the changed package's native writer and verify the worker ownership boundary."""
from contextlib import nullcontext
from functools import partial
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import build, reply_spare as spare, test_storage
from ..switch_build import change

HERE = Path(__file__).parent


def vectors():
    rows = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "ReplySpare.lean"],
                                   text=True).splitlines()
    if len(rows) != 16:
        raise ValueError("expected 16 capacity transitions")
    body = """
priv fn check_capacity(n: u64, parked: bool, expected: u64) {
    let tx = std.bytes.Bytes.with_capacity(n)
    assert tx.cap() == n
    if n > 0 { tx.push_byte(65) }
    if parked {
        let held = std.mem.replace<std.bytes.Bytes>(mut tx, std.bytes.Bytes.new())
        assert held.cap() == n
    }
    finish_reply_buffer(mut tx)
    assert tx.cap() == expected && tx.len() == 0
}
test "reply spare capacity" {
"""
    for row in rows:
        n, parked, expected = row.split()
        body += f"    check_capacity({n}, {parked}, {expected})\n"
    return body + "}\n"


class ReplySpare(unittest.TestCase):
    def test_cap(self):
        good = spare.RECYCLE + vectors()
        status, log = test_storage.native(good)
        self.assertEqual(status, 0, log)
        for broken in (change(good, "tx.clear()", "tx.push_byte(0)"),
                       change(good, "> MAX_REPLY_SPARE", ">= MAX_REPLY_SPARE"),
                       change(good, "> MAX_REPLY_SPARE", "> MAX_REPLY_SPARE + 1")):
            status, log = test_storage.native(broken)
            self.assertEqual(status, 1, log)
            self.assertIn("wire:check_capacity", log)

    def test_wiring(self):
        app = spare.application(test_storage.original("application"))
        self.assertEqual(app.count("std.mem.replace<std.bytes.Bytes>(mut tx, std.bytes.Bytes.new())"), 4)
        self.assertIn("mut visit, mut tx, pair, flush, mut exchange", app)
        workers = spare.workers(test_storage.original("shutdown"))
        self.assertEqual(workers.count("let spare = std.bytes.Bytes.new()"), 2)
        self.assertEqual(workers.count("move guest, mut spare)"), 2)
        self.assertIn("guest.place, mut visit, mut spare,", workers)
        self.assertIn("?? ()\n    finish_reply_buffer(mut spare)\n    leave_nest(mut visit)", workers)

    def test_encoder_and_park(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(spare, "TemporaryDirectory", return_value=nullcontext(tmp)), \
                    patch.object(build, "build", partial(build.build, check=True)):
                spare.compile_host(root / "unused", True)
            pkg = root / "src/blood"
            (pkg / "reply_spare_tests.blood").write_text((HERE / "reply_spare.blood.in").read_text())
            subprocess.run(["blood", "--db", root / "db", "test", "--engine", "native", "--release",
                            "-k", "reply spare", "-k", "message text shares"], cwd=pkg, check=True, timeout=140)

    def test_orders(self):
        from . import model
        model.check("safe", module="ReplySpare")
        for mode, symptom in (("alias", "ack = 2"), ("dirty", "used = 1"), ("restart", "sent = 0")):
            model.check(mode, symptom, module="ReplySpare")
