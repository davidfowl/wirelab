"""Compare the two disposable store changes with their exact boundaries."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import incoming, scratch, test_turn

HERE = Path(__file__).parent


def original(name):
    return subprocess.check_output(
        ["git", "show", test_turn.spacing.BASE + f":src/blood/{name}.blood"],
        cwd=test_turn.spacing.ROOT, text=True)


def native(code):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "package.blood").write_bytes(
            (test_turn.spacing.ROOT / "src/blood/package.blood").read_bytes())
        (root / "scratch.blood").write_text(code)
        result = subprocess.run(["blood", "test", "--engine", "native", "--release"],
                                cwd=root, capture_output=True, text=True, timeout=90)
        return result.returncode, result.stdout + result.stderr


class Storage(unittest.TestCase):
    def test_only_setup_moves(self):
        before = original("application")
        after = incoming.defer_request(before)
        self.assertCountEqual(before.splitlines(), after.splitlines())
        section = after.split("priv fn serve_exchanges<")[1]
        order = [section.index(s) for s in ("let until =", "let next = await_head(",
                                            "if next != .Request", "let req = Incoming {",
                                            "let plan = SessionHead.read(")]
        self.assertEqual(order, sorted(order))
        with self.assertRaises(ValueError):
            incoming.defer_request(after)

    def test_cache(self):
        src = scratch.workers(original("shutdown"))
        self.assertEqual(src.count("budget, move guest, mut spare)"), 2)
        self.assertIn("visit.upload is .None && reusable(visit.head.len(), visit.head.cap())", src)
        limit, = [s for s in original("limits").splitlines()
                  if s.startswith("priv const IO_BLOCK_BYTES:")]
        decision = test_turn.boundary.function(src, "reusable")
        cases = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                         HERE / "Scratch.lean"], text=True).splitlines()
        self.assertEqual(len(cases), 14)
        checks = ['test "worker spare" {']
        for row in cases:
            length, capacity, answer = row.split()
            checks.append(f"    assert reusable({length}, {capacity}) == {answer}")
        code = "\n".join([limit, decision, *checks, "}"])
        status, log = native(code)
        self.assertEqual(status, 0, log)
        for term, witness in (("length == 0", "reusable(1, 1)"),
                              ("capacity <= IO_BLOCK_BYTES", "reusable(0, 8193)")):
            status, log = native(code.replace(term, "true"))
            self.assertEqual(status, 1, log)
            line, = [n for n, s in enumerate(code.splitlines(), 1) if witness in s]
            self.assertIn("assert failed in wire:worker spare", log)
            self.assertIn(f"scratch.blood:{line}", log)
            self.assertIn("true != false", log)
