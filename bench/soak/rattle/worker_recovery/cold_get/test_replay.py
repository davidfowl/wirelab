"""Detect altered counts or dropped misses, retain a limit of aggregate checks."""
import json
import unittest

from . import replay


class Cold(unittest.TestCase):
    def setUp(self):
        self.records = list(map(json.loads, (replay.HERE / "first.jsonl").read_text().splitlines()))
        self.digest = self.records[0]["attempt"]["sha256"]

    def check(self, i=0):
        return replay.check(self.records[i], i, replay.ORDER[i], self.digest)

    def test_replay(self):
        for i in range(len(replay.ORDER)):
            self.check(i)

    def test_byte(self):
        self.records[0]["cuts"][-1]["tasks"][0][0] += 1
        with self.assertRaisesRegex(ValueError, "wire bytes"):
            self.check()

    def test_regression(self):
        cut = self.records[0]["cuts"][-1]
        task = max(cut["tasks"], key=lambda t: t[1])
        task[1] = 0
        with self.assertRaisesRegex(ValueError, "counter regression"):
            self.check()

    def test_miss(self):
        i = next(i for i, row in enumerate(self.records)
                 if any(r.startswith("quiet RSS") for r in row["reasons"]))
        self.records[i]["reasons"].clear()
        self.records[i]["attempt"]["misses"] = 0
        with self.assertRaisesRegex(ValueError, "missing driver miss"):
            self.check(i)

    def test_probe(self):
        self.records[0]["cuts"][1]["probes"].pop()
        with self.assertRaisesRegex(ValueError, "quiet queries"):
            self.check()

    def test_attribution_limit(self):
        # Offsetting changes can preserve total reads and the set of readers.
        before = self.check()
        a, b = self.records[0]["cuts"][-2:]
        x, y = [i for i, (old, new) in enumerate(zip(a["tasks"], b["tasks"], strict=True))
                if new[0] - old[0] > 1][:2]
        b["tasks"][x][0] -= 1
        b["tasks"][y][0] += 1
        self.assertEqual(before, self.check())
