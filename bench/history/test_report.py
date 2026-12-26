import json
import unittest

from .capture import HERE
from .report import render
from . import test_capture


class History(unittest.TestCase):
    def setUp(self):
        # The fixture invokes the real capture with a synthetic driver.
        self.capture = test_capture.Capture()
        self.capture.setUp()
        self.addCleanup(self.capture.doCleanups)
        self.root = self.capture.folder.parents[1] / "history"
        self.root.mkdir()
        self.capture.folder = self.root / "runs/same-id"
        self.runfile = self.capture.folder / "manifest.json"
        initial = json.loads((HERE / "legacy.json").read_text())[0]
        initial["path"] = "library.csv"
        (self.root.parent / "library.csv").symlink_to(HERE.parent / "library.csv")
        (self.root / "legacy.json").write_text(json.dumps([initial]))

    def test_complete_attempt(self):
        self.capture.run_capture(test_capture.COMPLETE)
        views = render(self.root)
        self.assertEqual(views["summary.csv"].count("same-id,"), 3)
        self.assertIn("50,000", views["RESULTS.md"])
        record = self.capture.manifest()
        for field, change in (("exit", 1), ("source", ""), ("host", {}), ("command", ["python"]),
                              ("sha256", "0" * 64), ("requests", 128),
                              ("binaries", {**record["binaries"], "verdict": "1" * 64})):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.runfile.write_text(json.dumps(record | {field: change}))
                render(self.root)

    def test_unfinished_or_failed_attempt(self):
        with self.assertRaises(ValueError):
            self.capture.run_capture(test_capture.PARTIAL)
        for status in ("failed", "running"):
            self.runfile.write_text(json.dumps(self.capture.manifest() | {"status": status}))
            views = render(self.root)
            self.assertNotIn("same-id", views["summary.csv"])
            self.assertIn("same-id", views["RESULTS.md"])
            self.assertIn(status, views["RESULTS.md"])
