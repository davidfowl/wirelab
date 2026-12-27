import json
from pathlib import Path
from statistics import median
import subprocess
import unittest

from .replay import checked, decision, together, triples

HERE = Path(__file__).parent


def load(name):
    return [json.loads(line) for line in (HERE / name).read_text().splitlines()]


class Repeat(unittest.TestCase):
    def setUp(self):
        self.rows = load("smoke.jsonl")

    def reject(self, message):
        with self.assertRaisesRegex(ValueError, message):
            list(checked(self.rows, smoke=True))

    def test_incomplete(self):
        self.rows.pop()
        self.reject("process count")

    def test_do_not_pool_smoke(self):
        with self.assertRaisesRegex(ValueError, "process count"):
            list(checked(self.rows))

    def test_runtime(self):
        self.rows[0]["jit"] = True
        self.reject("runtime")

    def test_changed_hash(self):
        self.rows[-1]["hashes"]["aot/Cold"] = "0" * 64
        self.reject("changed")

    def test_duplicate(self):
        self.rows[2]["batches"] = self.rows[1]["batches"]
        self.reject("duplicate")

    def test_single_warmup_copy(self):
        a, b = [row["batches"][0] for row in self.rows[1:3]]
        target, source = sorted((a, b), key=lambda batch: batch["warmups"][0]["closed"], reverse=True)
        target["warmups"][0] = source["warmups"][0]
        target["reader"][0] = source["reader"][0]
        self.reject("duplicate")

    def test_consistent_hash_edits_pass(self):
        for row in self.rows:
            row["hashes"]["aot/Cold"] = "0" * 64
        self.assertEqual(len(list(checked(self.rows, smoke=True))), 12)

    def test_overlap_across_depths(self):
        one, full = self.rows[0]["batches"]
        full["warmups"][0]["offer"] = one["measured"][-1]["closed"] - 1
        self.reject("overlapping")

    def test_missing_warmup(self):
        self.rows[0]["batches"][1]["warmups"].pop()
        self.reject("count")

    def test_wrong_cold_handler_count(self):
        self.rows[0]["batches"][1]["warmups"][0]["calls"] -= 1
        self.reject("listener")

    def test_reader(self):
        self.rows[0]["batches"][0]["reader"][5][1] = -1
        self.reject("reader clock")

    def test_marginal_medians(self):
        pairs = [(1, 1)] + [(1, 10)] * 12 + [(10, 1)] * 12
        group = {"pairs": pairs}
        for key, column in zip(("reply", "last"), zip(*pairs)):
            group[key] = (median(column), 5, 6)
            self.assertEqual(decision(group[key]), "lower")
        self.assertEqual(together(group), 1)

    def test_accounting(self):
        batch = self.rows[0]["batches"][0]
        samples = batch["measured"]
        values = sorted(t["reply"] - t["start"] for t in samples)
        # An inflated scheduling charge must remain in the measurement.
        batch["reader"][5][0] = batch["reader"][5][2] + 1
        measured = list(checked(self.rows, smoke=True))[0][3]
        self.assertEqual(measured["reply_p95"], values[23])
        self.assertGreater(measured["over"], 0)

    def test_observed_decisions(self):
        cases, expected, paired, counts = [], [], [], []
        for name, smoke in (("smoke.jsonl", True), ("cycles.jsonl", False), ("review.jsonl", False)):
            data = list(checked(load(name), smoke))
            for count in (1, 128):
                for reader in ("overlap", "separate"):
                    rows = [r for r in data if r[:2] == (count, reader)]
                    for group in triples(rows):
                        for key in ("reply", "last", "wait", "cpu"):
                            cases.append(",".join(map(str, group[key])))
                            expected.append(str(decision(group[key]) == "lower").lower())
                        pairs = group["pairs"]
                        args = [*group["reply"][1:], *group["last"][1:],
                                *(v for pair in pairs for v in pair)]
                        paired.append(" ".join(map(str, args)))
                        counts.append(str(together(group)))
        self.assertEqual(len(counts), 52)
        cmd = ["lean", "-DwarningAsError=true", "--run"]
        actual = subprocess.check_output([*cmd, HERE.parents[1] / "watch/Launch.lean", *cases],
                                         text=True, timeout=90)
        self.assertEqual(actual.splitlines(), expected)
        actual = subprocess.check_output([*cmd, HERE / "Joint.lean"], input="\n".join(paired) + "\n",
                                         text=True, timeout=90)
        self.assertEqual(actual.splitlines(), counts)
