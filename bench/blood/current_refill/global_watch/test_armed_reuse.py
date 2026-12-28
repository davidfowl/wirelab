"""Keep the original losses, the raw port collision and the independent replay."""
from contextlib import redirect_stdout
from copy import deepcopy
import gzip
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest

from . import armed_reuse as ordinary, armed_reuse_trace as trace

HERE = Path(__file__).resolve().parent
PARKED = "tests/server/admission/handover/window/watch/batch/qualification/parked/wide-controls.jsonl"
WIDE = "22a61440c213e9d588fc01581c96db15b7609224a99d625d707a082b8e2cdddf"


def archived():
    path = HERE.parents[3] / PARKED
    data = path.read_bytes() if path.exists() else subprocess.check_output(
        ["git", "show", "e19c5f8a:" + PARKED], cwd=HERE)
    assert sha256(data).hexdigest() == "2a6afd98e0f28c4e80b90d8afc93d54d9a3299e1a80c3b81c91816ca52221af9"
    return [r for r in map(json.loads, data.splitlines()) if r["case"] in ("crowded", "cost")]


def counts(row):
    return [row["admission"]["count"], row["reply"]["count"], row["reconnects"],
            row["announced"], row["last_announced"], row["lost"], row["lost_new"], row["noticed"]]


def lean(vectors):
    stdin = "".join(" ".join(map(str, v)) + "\n" for v in vectors)
    return subprocess.run(["lean", "-DwarningAsError=true", "--run", HERE / "ReuseCounts.lean"],
                          input=stdin, text=True, capture_output=True, timeout=30)


class Reuse(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = [HERE / f"armed-reuse{suffix}.jsonl" for suffix in ("", "-reverse")]
        cls.rows = [row for path in cls.paths for row in ordinary.original.read(path)]
        with gzip.open(HERE / "armed-reuse.jsonl.gz") as src:
            cls.marked = list(map(json.loads, src))

    def test_failures(self):
        plan = [p for p in ordinary.controls.schedule("wide") if p[1] in ("crowded", "cost")]
        for row, point in zip(archived(), plan, strict=True):
            ordinary.original.check_run(row, point, {"wide": WIDE})
            block, case, _ = point
            self.assertEqual((row["lost"], row["lost_new"], row["noticed"]), (block, 0, 0))
            self.assertEqual(ordinary.run.passed(case, row), block == 0)

    def test_both_orders(self):
        with redirect_stdout(StringIO()):
            for reverse, path in enumerate(self.paths):
                self.assertEqual(ordinary.replay(path, bool(reverse)), 0)
        self.assertEqual(sum(sum(r["done"]) if "done" in r else r["batches"] for r in self.rows), 16314)
        self.assertEqual(sum(r["announced"] for r in self.rows), 3195)

    def test_balance_alone_misses_loss(self):
        rows = [r for r in self.rows + self.marked + archived() if r["case"] == "cost"]
        vectors = [counts(r) for r in rows]
        expected = [str(a + f) for a, _, _, _, f, *_ in vectors]
        extra = []
        for row in rows:
            changed = dict(row, reconnects=row["reconnects"] + 1, lost_new=row["lost_new"] + 1)
            changed["error"] = trace.capture.cost.verdict(changed, count=ordinary.run.COUNT)
            ordinary.original.check_cost(changed)
            self.assertFalse(ordinary.run.passed("cost", changed))
            extra.append(counts(changed))
        result = lean(vectors + extra)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), expected * 2)
        vectors[-1][6] += 1
        self.assertIn("unbalanced reuse counts", lean(vectors).stderr)

    def test_ports(self):
        with self.assertRaisesRegex(ValueError, "duplicate client port"):
            trace.inspect(self.marked[1], "1", "cost")
        for row, (n, (_, case, _)) in zip(self.marked, ordinary.order(False), strict=True):
            pairs, forced, _, failures = trace.inspect(row, n, case, lifetimes=True)
            self.assertEqual((pairs, forced, failures, row["passed"]), (row["announced"], 0, [], True))
            self.assertFalse(any(e[0] == "S" for e in row["events"]))
        self.assertEqual(sum(r["announced"] for r in self.marked), 1583)
        streams = self.marked[1]["clients"]
        self.assertEqual(len(streams) - len({p for p, _ in streams}), 13)

    def test_mistakes(self):
        for field, reason in ((2, "seat"), (3, "stale seat"), (4, "wrong offer"), (None, "no worker offer")):
            row = deepcopy(self.marked[0])
            close = next(e for e in row["events"] if e[0] == "C")
            if field is None:
                row["events"].remove(close)
            else:
                close[field] += 8
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, reason):
                trace.inspect(row, "1", "crowded")
        row = deepcopy(self.marked[1])
        port, events = row["clients"][0]
        row["clients"].append([port, events])
        with self.assertRaisesRegex(ValueError, "overlapping lifetimes"):
            trace.inspect(row, "1", "cost", lifetimes=True)
