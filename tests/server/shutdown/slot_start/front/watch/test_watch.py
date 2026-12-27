import json
from pathlib import Path
from statistics import median
import subprocess
import unittest

from ..cold.replay import compare
from ..placement import direction
from .replay import checked, joint

HERE = Path(__file__).parent


class Startup(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "launch.jsonl").read_text().splitlines()))

    def reject(self, reason):
        with self.assertRaisesRegex(ValueError, reason):
            list(checked(self.rows))

    def test_dropped_process(self):
        self.rows.pop()
        self.reject("shorter")

    def test_swapped_host(self):
        self.rows[0]["hashes"]["Cold.dll"] = "0" * 64
        self.reject("build changed")

    def test_wrong_path(self):
        self.rows[0]["Watched"] = True
        self.reject("transport")

    def test_labels_are_insufficient(self):
        row = next(r for r in self.rows if r["mode"] == "early")
        row["Prepared"] = 1
        self.reject("preparation")

    def test_wrong_slot(self):
        t = self.rows[0]["target"]
        t["Session"] = t["front"] + 1
        self.reject("clock order")

    def test_open_before_accept(self):
        t = self.rows[0]["target"]
        t["Opening"] = t["Accepted"] - 1
        self.reject("clock order")

    def test_duplicate(self):
        self.rows[1]["target"] = self.rows[0]["target"]
        self.reject("duplicate launch")

    def test_reader_interval(self):
        t = self.rows[0]["target"]
        self.rows[0]["reader"][2] = t["sent"] - t["armed"] + 1
        self.reject("reader interval")

    def test_preserve_impossible_accounting(self):
        r = self.rows[0]["reader"]
        r[0] = r[2] + 1
        self.assertEqual(next(checked(self.rows))[2]["excess"], r[1] + 1)

    def test_blind_spot(self):
        # Consistent substitution cannot be detected by continuity alone.
        for row in self.rows:
            row["hashes"]["Cold.dll"] = "0" * 64
        self.assertEqual(len(list(checked(self.rows))), 720)

    def test_live_decisions(self):
        data = list(checked(self.rows))
        self.assertEqual(len(data), 720)
        args, expected = [], []
        for alt in ("portable", "early"):
            for count in (1, 128):
                for reader in ("overlap", "separate"):
                    rows = [(p, m) for a, p, m in data if (a, p[3], p[1]) == (alt, count, reader)]
                    self.assertEqual(sum(joint(rows)), int((alt, count, reader) == ("early", 1, "separate")))
                    for metric in ("setup", "last", "wait", "total"):
                        wins = 0
                        for i in range(0, len(rows), 15):
                            groups = [(rows[j][0][2], median(m[metric] for _, m in rows[j:j+5]))
                                      for j in range(i, i+15, 5)]
                            x, = [v for mode, v in groups if mode == "prepare"]
                            a, b = [v for mode, v in groups if mode == "direct"]
                            win = direction(x, a, b) == "later"
                            wins += win
                            args.append(f"{x},{a},{b}")
                            expected.append(str(win).lower())
                        self.assertEqual(wins, compare(rows, count, reader, metric)[2][0])
        self.assertEqual(len(args), 192)
        lines = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Launch.lean",
                                         *args], text=True, timeout=90)
        self.assertEqual(lines.splitlines(), expected)
