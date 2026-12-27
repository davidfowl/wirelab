"""Replay observations and compare the victim prefix with Lean."""
import json
from pathlib import Path
import subprocess
import unittest

from .check import CASES, LIMIT, check

HERE = Path(__file__).parent


def read(name, suffix=""):
    path = HERE / (name + suffix + ".jsonl")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    if len({row["binary"] for row in rows}) != 1 or any(row["server"] != name for row in rows):
        raise ValueError("mixed runs")
    expected = [(21, 0, i) for i in (0, 1)] if suffix.endswith("-edge") else [(n, k, None) for n, k in CASES]
    if [(r["count"], r["short"], r.get("extra")) for r in rows] != expected:
        raise ValueError("incomplete capture")
    return rows


def trimmed(row, limit=LIMIT, overhead=None):
    charges = [p["size"] + (p["envelope"] if overhead is None else overhead) for p in row["peers"]]
    for index in range(len(charges) + 1):
        if sum(charges[index:]) <= limit:
            return index


class Replies(unittest.TestCase):
    def test_observations(self):
        inputs, victims = [], []
        for name in ("blood", "rattle"):
            ordinary = read(name)
            for suffix in ("", "-review", "-edge", "-review-edge"):
                rows = read(name, suffix)
                self.assertEqual(ordinary[0]["binary"], rows[0]["binary"])
                for row in rows:
                    check(row)
                    charges = [p["size"] + p["envelope"] for p in row["peers"]]
                    inputs.append(",".join(map(str, [LIMIT, *charges])))
                    victims.append(str(sum(p["end"] != "complete" for p in row["peers"])))
        result = subprocess.check_output(
            ["lean", "-DwarningAsError=true", "--run", HERE / "Charge.lean", *inputs],
            timeout=120, text=True)
        self.assertEqual(result.splitlines(), victims)

    def test_age_inversion(self):
        for name in ("blood", "rattle"):
            rows = read(name, "-newest")
            self.assertNotEqual(rows[0]["binary"], read(name)[0]["binary"])
            for row, expected in zip(rows, ([], [21], [21, 22], [], [22]), strict=True):
                victims = [i for i, p in enumerate(row["peers"], 1) if p["end"] != "complete"]
                self.assertEqual(victims, expected)
                if expected:
                    with self.assertRaisesRegex(AssertionError, "interrupted"):
                        check(row)
                else:
                    check(row)

    def test_boundaries(self):
        for name in ("blood", "rattle"):
            ordinary, edge = read(name), read(name, "-edge")
            for limit, extra in ((127 << 20, 0), (LIMIT, 1)):
                self.assertEqual([trimmed(r) for r in ordinary],
                                 [trimmed(r, limit, extra) for r in ordinary])
                self.assertNotEqual([trimmed(r) for r in edge],
                                    [trimmed(r, limit, extra) for r in edge])
            self.assertEqual(trimmed(ordinary[-1], overhead=0), 1)
            self.assertEqual(trimmed(ordinary[-1]), 2)
            self.assertEqual([trimmed(r) for r in edge], [0, 1])

    def test_reject_timeout_and_late_probe(self):
        for key, value in (("end", "timeout"), ("probe_ns", 10**9), ("tx", 0), ("bytes", 0)):
            row = read("blood")[1]
            row["peers"][0][key] = value
            with self.assertRaises(AssertionError):
                check(row)
        row = read("rattle")[1]
        row["elapsed_ns"] = 30 * 10**9
        with self.assertRaisesRegex(AssertionError, "deadline"):
            check(row)

    def test_retained_misses(self):
        for name in ("blood", "rattle"):
            row = json.loads((HERE / f"{name}-diag.jsonl").read_text())
            self.assertGreaterEqual(row["complete_ns"], 10**9)
            self.assertGreaterEqual(row["kernel_ns"], 10**9)
            self.assertLessEqual(row["send_ns"], row["kernel_ns"])
            self.assertLessEqual(row["kernel_ns"], row["peek_ns"])
            self.assertLessEqual(row["peek_ns"], row["complete_ns"])
            self.assertLess(row["complete_ns"] - row["kernel_ns"], 1_200_000)
            self.assertLess(abs(row["clock_delta_ns"]), 4000)
            self.assertGreater(row["server_ticks_during"], 0)

    def test_repeat(self):
        for name in ("blood", "rattle"):
            row = json.loads((HERE / f"{name}-repeat.jsonl").read_text())
            self.assertEqual((row["server"], row["binary"]), (name, read(name)[0]["binary"]))
            self.assertEqual(row["cpus"], [0, 1])
            self.assertIs(row["drained"], True)
            self.assertLess(abs(row["clock_delta_ns"]), 10**6)
            self.assertTrue(0 < row["kernel_ns"] <= row["peek_ns"] <= row["complete_ns"] < 10**9)
