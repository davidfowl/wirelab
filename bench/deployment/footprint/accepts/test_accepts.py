from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import report
from .limit import ROOT, limit


class Check(unittest.TestCase):
    def setUp(self):
        self.rows = report.read(report.HERE / "heap.jsonl")

    def test_heap(self):
        report.counts(self.rows)

    def test_missing_accept(self):
        self.rows[0]["accepts"]["operations"]["pending"] -= 1
        with self.assertRaisesRegex(ValueError, "operations"):
            report.counts(self.rows)

    def test_unlinked_callback(self):
        self.rows[1]["accepts"]["eventArgs"]["pending"] -= 1
        with self.assertRaisesRegex(ValueError, "eventArgs"):
            report.counts(self.rows)

    def test_missed_waiter(self):
        self.rows[1]["accepts"]["waiters"]["pending"] -= 1
        with self.assertRaisesRegex(ValueError, "waiters"):
            report.counts(self.rows)

    def test_wrong_control(self):
        self.rows[0]["build"] = self.rows[1]["build"]
        with self.assertRaisesRegex(ValueError, "binary"):
            report.counts(self.rows)

    def test_complete(self):
        report.trials(report.read(report.HERE / "timing.jsonl"))

    def test_extra_connection_at_barrier(self):
        rows = report.read(report.HERE / "timing.jsonl")
        rows[0]["initial"]["established"] += 1
        with self.assertRaisesRegex(ValueError, "socket"):
            report.trials(rows)

    def test_swapped_candidate(self):
        rows = report.read(report.HERE / "timing.jsonl")
        rows[1]["build"] = rows[0]["build"]
        with self.assertRaisesRegex(ValueError, "binary|candidate"):
            report.trials(rows)

    def test_interrupted(self):
        rows = report.read(report.HERE / "interrupted.jsonl")
        report.trials(rows, interrupted=True)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            report.trials(rows)

    def test_expected_fresh_connections(self):
        rows = report.read(report.HERE / "interrupted.jsonl")
        next(r for r in rows if r["case"] == "close")["load"]["redials"] -= 1
        with self.assertRaisesRegex(ValueError, "fresh"):
            report.trials(rows, interrupted=True)

    def test_release_before_serve(self):
        source = ROOT / "src/csharp/Server.cs"
        with self.assertRaisesRegex(ValueError, "disposable"):
            limit(source)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "Server.cs"
            for late in (False, True):
                path.write_text(source.read_text())
                limit(path, late)
                code = path.read_text()
                self.assertLess(code.index("await launch"), code.index("await permits.WaitAsync"))
                self.assertLess(code.index("await permits.WaitAsync"), code.index("await listener.AcceptAsync"))
                self.assertEqual(code.rindex("permits.Release()") > code.index("await Serve(accepted)"), late)
