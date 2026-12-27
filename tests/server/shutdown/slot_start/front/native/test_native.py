import json
from pathlib import Path
from statistics import median
import subprocess
import unittest

from .replay import checked, compare, joint

HERE = Path(__file__).parent


class NativeLaunch(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "cold.jsonl").read_text().splitlines()))

    def reject(self, message):
        with self.assertRaisesRegex(ValueError, message):
            list(checked(self.rows))

    def test_partial(self):
        self.rows.pop()
        self.reject("shorter")

    def test_labels_do_not_establish_native_code(self):
        self.rows[0]["jit"] = True
        self.reject("runtime")

    def test_collector(self):
        self.rows[0]["serverGC"] = 1
        self.reject("runtime")

    def test_wrong_runtime(self):
        self.rows[0]["runtime"] = "11.0.0"
        self.reject("runtime")

    def test_duplicate(self):
        self.rows[1]["target"] = self.rows[0]["target"]
        self.reject("duplicate")

    def test_changed_image(self):
        self.rows[-1]["hashes"]["aot/Cold"] = "a" * 64
        self.reject("build changed")

    def test_alias(self):
        pins = self.rows[0]["hashes"]
        pins["jit/Cold"] = pins["aot/Cold"]
        self.reject("identities")

    def test_continuity_does_not_authenticate(self):
        for row in self.rows:
            row["hashes"]["aot/Cold"] = "0" * 64
        self.assertEqual(len(list(checked(self.rows))), 360)

    def test_missing_handler(self):
        self.rows[5]["target"]["calls"] -= 1
        self.reject("listener")

    def test_reader(self):
        self.rows[0]["reader"][1] = -1
        self.reject("reader interval")

    def test_clock(self):
        t = self.rows[0]["target"]
        t["reply"] = t["front"] - 1
        self.reject("wrong order")

    def test_observations(self):
        samples = list(checked(self.rows))
        self.assertEqual(sum(m["excess"] > 0 for _, m in samples), 8)
        args, expected = [], []
        for count, reader, wins in [(1, "overlap", 4), (1, "separate", 5),
                                    (128, "overlap", 3), (128, "separate", 3)]:
            group = [(p, m) for p, m in samples if p[1] == reader and p[3] == count]
            self.assertEqual(sum(joint(group)), wins)
            for metric in ("wait", "total", "last", "cpu"):
                lower = 0
                for start in range(0, len(group), 15):
                    medians = [(group[i][0][2], median(m[metric] for _, m in group[i:i+5]))
                               for i in range(start, start+15, 5)]
                    x, = [v for role, v in medians if role == "prepare"]
                    a, b = [v for role, v in medians if role == "direct"]
                    args.append(f"{x},{a},{b}")
                    improvement = x + abs(a - b) < min(a, b)
                    expected.append(str(improvement).lower())
                    lower += improvement
                self.assertEqual(compare(group, count, reader, metric)[2][0], lower)
        self.assertEqual(len(args), 96)
        output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                          HERE.parent / "watch/Launch.lean", *args],
                                         text=True, timeout=90)
        self.assertEqual(output.splitlines(), expected)

    def test_independent_rebuild(self):
        from .capture import order
        from ..cold.replay import check_listener
        from ..placement import direction

        smoke = list(map(json.loads, (HERE / "smoke.jsonl").read_text().splitlines()))
        review = list(map(json.loads, (HERE / "review.jsonl").read_text().splitlines()))
        first = [p for p in order() if p[0] < 6 and p[3] == 128]
        for points, rows in ((order(True), smoke), (first, review)):
            for point, row in zip(points, rows, strict=True):
                self.assertEqual(point, tuple(row["point"]))
                self.assertIs(row["jit"], point[2] == "jit")
                self.assertIs(row["serverGC"], True)
                self.assertIsNone(row["prep"])
                self.assertEqual(row["runtime"], "11.0.1")
                check_listener(row["target"], point[3])
        self.assertTrue(all(r["hashes"] == smoke[0]["hashes"] for r in smoke))
        # The reviewer called sample directly for these triples, without
        # per-process fingerprints. Do not merge them into the full capture.
        for reader in ("overlap", "separate"):
            times = [row["target"] for row in review if row["point"][1] == reader]
            wins = []
            for measure in (lambda t: t["reply"] - t["send"], lambda t: t["reply"],
                            lambda t: t["last"] - t["start"]):
                values = [median(map(measure, times[i:i+5])) for i in (0, 5, 10)]
                self.assertLess(values[0], min(values[1:]))
                wins.append(direction(*values) == "later")
            self.assertEqual(all(wins), reader == "separate")
