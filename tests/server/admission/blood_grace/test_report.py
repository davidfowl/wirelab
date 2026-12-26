import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from .report import MS, check, replay, report

HERE = Path(__file__).parent


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.lines = (HERE / "results.jsonl").read_text().splitlines()
        self.stock, self.age, self.ranked = map(json.loads, self.lines[1:4])

    def rejects(self, row):
        with self.assertRaises(ValueError):
            check(row)

    def test_retained_failures(self):
        for name in ("results", "repeat", "bound"):
            groups = replay(HERE / (name + ".jsonl"))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(report(groups), 1)
            self.assertEqual(sum(map(len, groups.values())), 54)
            self.assertTrue(any(r["failed"] for r in groups["return", "stock"]))

    def test_missing_or_reordered_launch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "capture"
            for lines in (self.lines[:-1], self.lines + self.lines[-1:],
                          self.lines[:1] + self.lines[2:4] + self.lines[1:2] + self.lines[4:]):
                path.write_text("\n".join(lines))
                with self.assertRaises(ValueError):
                    replay(path)

    def test_wrong_arm(self):
        self.stock["arm"] = "age"
        self.rejects(self.stock)
        self.ranked["arm"] = "stock"
        self.rejects(self.ranked)

    def test_early_follow(self):
        self.age["follow"]["attempt"] = self.age["waiter"]["start"] + 179 * MS
        self.rejects(self.age)

    def test_missing_pressure(self):
        self.stock["waiter"]["start"] = self.stock["first"]
        self.rejects(self.stock)

    def test_no_prefix(self):
        self.stock["events"] = [e.replace(" read 1", " read 2") for e in self.stock["events"]]
        self.rejects(self.stock)

    def test_disguised_loss(self):
        self.stock["follow"]["result"] = "ok"
        self.rejects(self.stock)

    def test_contradictory_closure(self):
        self.age["closed"] = []
        self.rejects(self.age)

    def test_stale_retirement(self):
        for i, e in enumerate(self.stock["events"]):
            if " retire " in e:
                self.stock["events"][i] = e.rsplit(" ", 1)[0] + " 1"
        self.rejects(self.stock)

    def test_wrong_order(self):
        self.age["waiter"]["done"] = self.age["waiter"]["sent"]
        self.rejects(self.age)

    def test_swapped_quiet_policies(self):
        age, ranked = map(json.loads, self.lines[5:7])
        self.assertEqual((age["case"], ranked["case"]), ("quiet", "quiet"))
        # The reverse substitution can escape the decision check. After
        # 300 ms the two algorithms agree, even if earlier polls were delayed.
        age["arm"] = "ranked"
        self.assertFalse(check(age)["window"])
        ranked["arm"] = "age"
        self.rejects(ranked)

    def test_bound_launch(self):
        lines = (HERE / "bound.jsonl").read_text().splitlines()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "capture"
            for value in (None, json.loads(lines[0])["builds"]["ranked"]):
                row = json.loads(lines[1])
                if value:
                    row["binary"] = value
                else:
                    del row["binary"]
                path.write_text("\n".join([lines[0], json.dumps(row)] + lines[2:]))
                with self.assertRaisesRegex(ValueError, "wrong launch binary"):
                    replay(path)
