"""Detect altered counts or dropped misses, retain a limit of aggregate checks."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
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


class Historical(unittest.TestCase):
    # Exact observations apply only to the checked-in native captures.
    def drift(self, name, index, cuts):
        expected = -12 if (name, index) == ("review", 4) else 0
        self.assertEqual([c["from_start"] for c in cuts[1:]], [expected] * 3,
                         "historical drift changed")

    def test_archives(self):
        for name, misses in (("first", [0, 1, 1, 0, 0, 1]), ("review", [0] * 6)):
            path = replay.HERE / f"{name}.jsonl"
            trials = replay.replay(path)
            self.assertEqual([trial["misses"] for trial, _ in trials], misses)
            for (_, cuts), line in zip(trials, path.read_text().splitlines(), strict=True):
                digest = json.loads(line)["attempt"]["sha256"]
                self.assertEqual(digest, "381c55a07616e2c84168de3507d9e534f77a713acfbe5017b228dad88a15baf2")
                self.assertEqual([c["size_error"] for c in cuts[1:]], [0] * 3)
            for i, (_, cuts) in enumerate(trials):
                self.drift(name, i, cuts)

    def test_erased_drift(self):
        lines = (replay.HERE / "review.jsonl").read_text().splitlines()
        record = json.loads(lines[4])
        cuts = record["cuts"]
        # Shift a single task's fault count by three in all post-start
        # snapshots. Byte counts, monotonicity and quiet RSS survive.
        i = next(i for i, (old, new) in enumerate(zip(cuts[0]["tasks"], cuts[1]["tasks"], strict=True))
                 if new[1] - old[1] >= 3)
        for cut in cuts[1:]:
            cut["tasks"][i][1] -= 3
        lines[4] = json.dumps(record)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "new.jsonl"
            path.write_text("\n".join(lines))
            changed = replay.replay(path)[4][1]
        self.assertEqual([c["from_start"] for c in changed[1:]], [0, 0, 0])
        with self.assertRaisesRegex(AssertionError, "historical drift changed"):
            self.drift("review", 4, changed)
