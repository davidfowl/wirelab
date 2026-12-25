"""Challenge the saved counters and build identities without starting a listener."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from run import HERE, replay


def read():
    return list(map(json.loads, (HERE / "results.jsonl").read_text().splitlines()))


class Check(unittest.TestCase):
    def run_rows(self, rows):
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            path = Path(tmp) / "results.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in rows))
            replay(path)

    def test_sequence(self):
        rows = read()
        self.run_rows(rows)
        for bad in (rows[1:], rows[:-1], rows + rows[:1], rows[::-1]):
            with self.assertRaises(ValueError):
                self.run_rows(bad)

    def test_counts(self):
        for key, n in (("calls", 1), ("awaits", 0), ("migrated", 2000),
                       ("errors", 1), ("reusedMigrated", -1), ("suspended", True)):
            rows = read()
            rows[0]["observed"]["stats"]["RequestLine"][key] = n
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.run_rows(rows)

    def test_joint_count(self):
        rows = read()
        item = rows[0]["observed"]["stats"]["Fill"]
        item.update(suspended=10, awaits=10, migrated=8, reused=7, reusedMigrated=4)
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.run_rows(rows)

    def test_control(self):
        rows = read()
        item = rows[1]["observed"]["stats"]["Fill"]
        item.update(migrated=0, reused=1, reusedMigrated=0)
        with self.assertRaisesRegex(ValueError, "previous pooled"):
            self.run_rows(rows)

    def test_identity(self):
        for name in ("Probe.dll", "Http11.dll"):
            rows = read()
            for row in rows:
                if not row["pooled"]:
                    row["hashes"][name] = "a" * 64 if name == "Probe.dll" else rows[0]["hashes"][name]
            with self.assertRaises(ValueError):
                self.run_rows(rows)
