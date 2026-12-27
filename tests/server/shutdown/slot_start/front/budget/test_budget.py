from contextlib import redirect_stdout
import gzip
import io
import json
from pathlib import Path
import subprocess
import unittest

from .accounting.replay import ARCHIVES
from .replay import MS, checked, evaluate, read, report

HERE = Path(__file__).parent
STARTS = HERE / "starts.jsonl.gz"


class Budget(unittest.TestCase):
    def test_bad_totals(self):
        for path, indices in [(STARTS, [83]), (HERE / "repeat.jsonl.gz", [8, 42])]:
            cells, errors = read(path)
            self.assertEqual([index for index, _, _ in errors], indices)
            with redirect_stdout(io.StringIO()):
                self.assertFalse(report(cells, errors))

    def test_same_binaries(self):
        # Replay checks every row against the first one within each archive.
        with gzip.open(STARTS, "rt") as a, gzip.open(HERE / "repeat.jsonl.gz", "rt") as b:
            self.assertEqual(json.loads(next(a))["hashes"], json.loads(next(b))["hashes"])

    def test_unresolved_clock(self):
        with gzip.open(STARTS, "rt") as stream:
            row = json.loads(next(stream))
        sample = row["batches"][0]["measured"][0]
        sample["front"] = sample["last"] = sample["reply"] = sample["start"]
        with self.assertRaisesRegex(ValueError, "unresolved front"):
            checked([row])

    def test_incomplete(self):
        with self.assertRaisesRegex(ValueError, "300 measurements"):
            evaluate([(1, 1)], [1])
        with gzip.open(STARTS, "rt") as stream:
            row = json.loads(next(stream))
        with self.assertRaises(ValueError):
            checked([row])
        row["batches"][0]["reader"][0] = [1, 1, 2]
        with self.assertRaisesRegex(ValueError, "unexpected reader"):
            checked([row])

    def test_decisions(self):
        cases, decisions = [], []

        def check(pairs, warm, expected):
            self.assertEqual(evaluate(pairs, warm)[0], expected)
            cases.append(" ".join(map(str, [*(v for pair in pairs for v in pair), *warm])))
            decisions.append(str(expected).lower())

        for path in (STARTS, HERE / "repeat.jsonl.gz", *ARCHIVES):
            cells, _ = read(path)
            self.assertEqual(len(cells), 16)
            for batches in cells.values():
                check([p for b in batches for p in b["pairs"]],
                      [v for b in batches for v in b["warm"]], True)
        fast = (3*MS, 10*MS)
        warm = [1000*MS - 1] * 60
        check([fast] * 300, warm, True)
        check([fast] * 300, [*warm[:-1], 1000*MS], False)
        check([fast] * 299 + [(1000*MS, 1)], warm, False)
        for ms, allowed in ((30, 15), (100, 3)):
            late = [(ms*MS + 1, 1)] * allowed
            check(late + [(1, ms*MS)] + [fast] * (299 - allowed), warm, True)
            check(late + [(1, ms*MS + 1)] + [fast] * (299 - allowed), warm, False)
        # Each marginal can have a majority while the joint count is one short.
        split = [(3*MS + 1, 1)] * 75 + [(1, 10*MS + 1)] * 75
        check([fast] * 150 + split, warm, True)
        check([fast] * 149 + split + [split[0]], warm, False)
        output = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", HERE / "Budget.lean"],
            input="\n".join(cases) + "\n", text=True, timeout=90)
        self.assertEqual(output.splitlines(), decisions)
