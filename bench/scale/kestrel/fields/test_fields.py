from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import unittest

from .report import HERE, controls, inline, replay
from .run import packets, SHORT, WIDE


class Fields(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = list(map(json.loads, (HERE / "trials.jsonl").read_text().splitlines()))

    def test_ordinary_ambiguity(self):
        for kind in (SHORT, WIDE):
            for i, (wire, _, last) in enumerate(packets(kind)):
                lines = wire.split(b"\r\n")[1:-2]
                self.assertEqual(last, i == 63)
                self.assertEqual(len(lines), 50 if kind == WIDE else 1 + int(last))
                fields = dict(line.split(b": ", 1) for line in lines)
                self.assertEqual(fields.get(b"X-Field-24"), fields.get(b"X-Field-25"))
                self.assertEqual(b"Connection" in fields, last)

    def test_counters(self):
        self.assertEqual(len(replay(self.rows)), 100)
        self.assertEqual(sum(row["all"][0] for row in self.rows), 409600)
        self.assertEqual(sum(row["warm"] for row in self.rows), 102400)
        with self.assertRaises(ValueError):
            replay(self.rows[:-1])

    def test_wrong_launch_or_clock(self):
        for key, value in (("core", "wrong"), ("size", 64), ("warm", 0), ("kind", WIDE),
                           ("cpu_ns", -1), ("wall_ns", 1), ("all", [4096, 1, 1, 1])):
            rows = deepcopy(self.rows)
            rows[0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay(rows)
        rows = deepcopy(self.rows)
        rows[1]["pins"]["Paired.dll"] = "a"*64
        with self.assertRaisesRegex(ValueError, "build"):
            replay(rows)

    def test_control_survived(self):
        lines = (HERE / "controls.txt").read_text().splitlines()
        with redirect_stdout(StringIO()):
            controls(lines)
            altered = list(lines)
            altered[-2] = altered[-2].replace("first 1", "first 2", 1)
            with self.assertRaisesRegex(ValueError, "wrong altered body"):
                controls(altered)
            lines[-1] = lines[0].replace("full ", "neighbor ")
            with self.assertRaisesRegex(ValueError, "wire disagreement"):
                controls(lines)

    def test_allocation_scope(self):
        lines = (HERE / "inline.csv").read_text().splitlines()
        data = inline(lines)
        for (batch, kind, mode, _), value in data.items():
            self.assertEqual(value, data[batch, kind, mode, 1])
        with self.assertRaises(ValueError):
            inline(lines[::-1])

    def test_limits(self):
        rows = deepcopy(self.rows)
        rows[0]["allocated"] += 1024
        self.assertNotEqual(replay(rows), replay(self.rows))
