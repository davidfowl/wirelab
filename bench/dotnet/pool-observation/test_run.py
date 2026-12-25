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

    def test_parent_waits(self):
        rows = read()
        item = rows[0]["observed"]["stats"]["Fill"]
        item["awaits"] += 1
        with self.assertRaisesRegex(ValueError, "multiple awaits"):
            self.run_rows(rows)
        rows = read()
        item = rows[0]["observed"]["stats"]["RequestLine"]
        item["awaits"] = rows[0]["observed"]["stats"]["Fill"]["suspended"] + 1
        with self.assertRaisesRegex(ValueError, "parent suspended"):
            self.run_rows(rows)

    def test_impossible_call_trees(self):
        # One connection, 64 nonpipelined requests. Keep each method's
        # counters internally consistent while breaking a caller constraint.
        def counts(calls, suspended, awaits):
            return dict(calls=calls, suspended=suspended, awaits=awaits,
                        migrated=0, reused=0, reusedMigrated=0, errors=0)

        for fills, direct_and_nested, nested, parents, message in (
            (64, 62, (0, 0), (61, 62), "second parent await"),
            (126, 62, (62, 62), (62, 62), "field refill"),
            (66, 66, (0, 0), (65, 65), "parent suspended"),
            (114, 52, (40, 50), (34, 40), "second parent await"),
        ):
            rows = read()
            rows[0]["observed"]["stats"] = {
                "Fill": counts(fills, direct_and_nested, direct_and_nested),
                "ReadLineBytes": counts(193, *nested),
                "RequestLine": counts(193, *parents),
            }
            with self.subTest(nested=nested, parents=parents), self.assertRaisesRegex(ValueError, message):
                self.run_rows(rows)

    def test_physical_limits(self):
        rows = read()
        rows[0]["observed"]["stats"]["Fill"]["calls"] = 10_000_000
        with self.assertRaisesRegex(ValueError, "input bytes"):
            self.run_rows(rows)
        rows = read()
        rows[0]["observed"]["stats"]["ReadLineBytes"].update(suspended=1, awaits=1)
        with self.assertRaisesRegex(ValueError, "field refill"):
            self.run_rows(rows)
        rows = read()
        item = rows[4]["observed"]["stats"]["Fill"]
        item.update(reused=item["suspended"] - 1, migrated=0, reusedMigrated=0)
        with self.assertRaisesRegex(ValueError, "still-pending"):
            self.run_rows(rows)

    def test_identity(self):
        for name in ("Probe.dll", "Http11.dll"):
            rows = read()
            for row in rows:
                if not row["pooled"]:
                    row["hashes"][name] = "a" * 64 if name == "Probe.dll" else rows[0]["hashes"][name]
            with self.assertRaises(ValueError):
                self.run_rows(rows)
