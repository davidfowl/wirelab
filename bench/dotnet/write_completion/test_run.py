import json
from pathlib import Path
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

from . import compact, run


class CompletionTests(unittest.TestCase):
    def test_transform(self):
        for source in ("", run.STOCK * 2):
            with self.assertRaises(ValueError):
                run.candidate(source)
        candidate = run.candidate(run.STOCK)
        for fault, (before, after, _) in run.FAULTS.items():
            self.assertEqual(candidate.count(before), 1)
            self.assertEqual(run.candidate(run.STOCK, fault), candidate.replace(before, after))

    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.source = Path(work.name) / "input"
        self.target = Path(work.name) / "output"
        shutil.copytree(run.HERE / "results", self.source)
        self.path = self.source / "1-stock.json"
        self.data = json.loads(self.path.read_text())
        self.case = self.data["Benchmarks"][0]

    def test_export(self):
        expected = self.path.read_bytes()
        self.case["extra"] = "discard"
        self.case["Measurements"].append(dict(IterationMode="Overhead", IterationStage="Actual"))
        self.path.write_text(json.dumps(self.data))
        with redirect_stdout(StringIO()):
            compact.compact(self.source, self.target)
        self.assertEqual((self.target / self.path.name).read_bytes(), expected)
        for path in self.source.iterdir():
            if path != self.path:
                self.assertEqual((self.target / path.name).read_bytes(), path.read_bytes())

    def test_bad_indices(self):
        for invalid in (True, 1.0, 2):
            with self.subTest(index=invalid), self.assertRaises(ValueError):
                self.case["Measurements"][0]["IterationIndex"] = invalid
                self.path.write_text(json.dumps(self.data))
                compact.compact(self.source, self.target.with_name(str(invalid)))

    def test_missing_pair(self):
        path = self.source / "ab.csv"
        path.write_text("".join(path.read_text().splitlines(keepends=True)[:-1]))
        with self.assertRaises(ValueError):
            compact.compact(self.source, self.target)
