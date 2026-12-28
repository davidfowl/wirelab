"""Run offline against all launches, including negative controls."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from .report import HERE, STAGES, paired, read, validate, validate_probe
from .run import schedule


class Budget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = read(HERE)

    def test_schedule(self):
        self.assertEqual([len(self.data[s]) for s in STAGES], [6, 14, 32, 12, 32, 8, 32, 2])
        for stage in ("confirm", "follow", "sampled"):
            for case in ("burst", "four"):
                arms = [arm for _, name, arm, _ in schedule(stage) if name == case]
                self.assertTrue(all(len(set(arms[i::4])) == 4 for i in range(4)))

    def test_missing_row(self):
        with tempfile.TemporaryDirectory() as folder:
            data = (HERE / "probe.jsonl").read_text().splitlines()
            (Path(folder) / "probe.jsonl").write_text("\n".join(data[:-1]))
            with self.assertRaisesRegex(ValueError, "longer"):
                read(Path(folder))

    def test_pin(self):
        hashes = {}
        jobs = list(schedule("confirm"))
        rows = deepcopy(self.data["confirm"])
        validate(rows[0], jobs[0], hashes)
        rows[2]["hashes"]["Store"] = "f" * 64
        with self.assertRaisesRegex(ValueError, "binary"):
            validate(rows[2], jobs[2], hashes)

    def test_settings(self):
        for r in self.data["probe"]:
            if r["arm"] in ("stock", "projected"):
                continue
            row = deepcopy(r)
            row["config"] = self.data["probe"][0]["config"]
            with self.assertRaises(ValueError):
                validate_probe(row)

    def test_ordinary(self):
        row = deepcopy(self.data["confirm"][0])
        row["before"] = {}
        with self.assertRaisesRegex(ValueError, "instrumented"):
            validate(row, next(schedule("confirm")), {})

    def test_gate(self):
        rows = deepcopy(self.data["confirm"])
        for r in rows:
            r.update(end=100 if r["arm"] == "projected" else 200, wallNs=10, cpuNs=10,
                     latency=[10, 20], exchange=[8, 12])
        self.assertTrue(paired(rows, "burst", "projected")[2])
        rows[1]["end"] = 200
        self.assertFalse(paired(rows, "burst", "projected")[2])
        rows[1]["end"] = 100
        for field, value in (("cpuNs", 11), ("wallNs", 11), ("latency", [11, 20]),
                             ("latency", [10, 21]), ("exchange", [8, 13])):
            trial = deepcopy(rows)
            for r in trial:
                if r["arm"] == "projected":
                    r[field] = value
            self.assertFalse(paired(trial, "burst", "projected")[2])

    def test_sampled_gate(self):
        rows = deepcopy(self.data["sampled"])
        for r in rows:
            value = 100 if r["arm"] == "combined2" else 200
            r.update(end=value, warm=value, samples=[value], wallNs=10, cpuNs=10,
                     latency=[10, 20], exchange=[8, 12])
        self.assertTrue(paired(rows, "burst", "combined2")[2])
        rows[1]["samples"] = [200]
        self.assertFalse(paired(rows, "burst", "combined2")[2])
