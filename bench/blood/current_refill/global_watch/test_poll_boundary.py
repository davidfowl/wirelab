"""Preserve poll brackets and all missed waiters in both orders."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest

from . import poll_boundary as p, test_eight_split

HERE = Path(__file__).parent
LIMIT = p.kernel.dispatch.LIMIT


class PollChecks(unittest.TestCase):
    def test_saved(self):
        for reverse, suffix in enumerate(("", "-reverse")):
            path = HERE / f"poll-boundary{suffix}.jsonl.gz"
            with gzip.open(path) as stream:
                rows = list(map(json.loads, stream))
            test_eight_split.judge(self, rows, count=3)
            with redirect_stdout(StringIO()) as out:
                self.assertEqual(p.replay(path, reverse), 1)
            values = list(map(json.loads, out.getvalue().splitlines()))
            self.assertEqual(len(values), 3)
            self.assertEqual(sum(r["longer"] for r in values), 920 if reverse else 927)
            self.assertEqual(sum(r["before"] for r in values), 64 if reverse else 81)
            self.assertEqual(sum(r.get("uncertain", 0) for r in values), int(reverse))
            for r in values:
                self.assertEqual(r["before"] + r["during"] + r.get("uncertain", 0), 312)
                self.assertGreaterEqual(r["waiter"], r["first"])
                self.assertGreaterEqual(r["without_scan"], LIMIT)
                self.assertEqual(r["without_to_end"] < LIMIT, r["name"] == "4")
                for key in ("without_overlap_low", "without_overlap_high"):
                    self.assertEqual(r[key] < LIMIT, r["name"] == "4" and not reverse)

    def test_bad_poll(self):
        with gzip.open(HERE / "poll-boundary.jsonl.gz") as stream:
            row = json.loads(next(stream))
        pos = next(i for i, line in enumerate(row["marks"]) if int(line.split()[2]) == 2)
        mark = list(map(int, row["marks"][pos].split()))
        for slot, value in ((9, 0), (9, mark[10] + 1), (10, mark[4] + 1), (11, mark[12]), (12, 0)):
            wrong = mark.copy()
            wrong[slot] = value
            row["marks"][pos] = " ".join(map(str, wrong))
            with self.subTest(slot=slot), self.assertRaisesRegex(ValueError, "unmatched poll"):
                p.partition(row)
        mark[9:11] = [1, 2]  # A coherent but stale poll from before the send.
        row["marks"][pos] = " ".join(map(str, mark))
        with self.assertRaisesRegex(ValueError, "TX may follow poll"):
            p.partition(row)

    def test_straddles_entry(self):
        cmd = ["lean", "-DwarningAsError=true", "--run", HERE / "PollBoundary.lean"]
        ok = "1 3 2 7 9\n"
        got = subprocess.check_output(cmd, input=ok * 312, text=True, timeout=45)
        self.assertEqual(got.splitlines(), ["4 6 2"] * 312)
        bad = subprocess.run(cmd, input=ok * 311 + "1 8 2 7 9\n",
                             capture_output=True, text=True, timeout=45)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("inconsistent poll boundary", bad.stdout + bad.stderr)
