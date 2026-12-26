from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest

from check import HERE, check, replay, verify_jobs, verify_processes


class FixedBuilds(unittest.TestCase):
    def setUp(self):
        base = self.enterContext(TemporaryDirectory())
        self.root = Path(base) / "copy"
        copytree(HERE / "results", self.root)

    def test_saved(self):
        with redirect_stdout(StringIO()) as output:
            check(self.root)
        self.assertEqual(output.getvalue().count("slice vs stock"), 2)

    def test_rebuild_between_runs(self):
        for field in ("library", "driver"):
            with self.subTest(field=field):
                path = self.root / "repeat/runs.jsonl"
                original = path.read_text()
                rows = list(map(json.loads, original.splitlines()))
                # A whole-run replacement is internally consistent and passes
                # the single-run comparison. The joint check must catch it.
                for row in rows:
                    if field == "driver" or row["arm"] == "slice":
                        row[field] = "a" * 64
                path.write_text("".join(json.dumps(row) + "\n" for row in rows))
                replay.read(path.parent)
                with self.assertRaisesRegex(ValueError, "assembly across repetitions"):
                    verify_processes(self.root)
                path.write_text(original)

    def test_different_cpu(self):
        path = self.root / "repeat/host.json"
        host = json.loads(path.read_text())
        host["cpu"] += 1
        path.write_text(json.dumps(host))
        with self.assertRaisesRegex(ValueError, "process settings"):
            verify_processes(self.root)

    def test_benchmark_identity(self):
        builds, host = verify_processes(self.root)
        path = self.root / "jobs.json"
        original = path.read_text()
        for key, value in (("library", builds["slice"]["library"]), ("driver", "a" * 64),
                           ("arm", "slice"), ("sha256", "b" * 64)):
            metadata = json.loads(original)
            metadata["jobs"][0][key] = value
            path.write_text(json.dumps(metadata))
            with self.subTest(field=key), self.assertRaises(ValueError):
                verify_jobs(self.root, builds, host)


if __name__ == "__main__":
    unittest.main()
