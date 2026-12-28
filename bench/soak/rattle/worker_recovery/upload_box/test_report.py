import json
from pathlib import Path
import unittest

from .report import replay, validate, validate_paced


class Events(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("events.json").read_text())
        self.rows = self.data["starts"][0]

    def test_archive(self):
        size, runs, gaps = replay()
        self.assertEqual([g["uploads"] for g in gaps.values()], [4] * 4)
        self.assertGreater(size, 0)
        for counts in runs:
            self.assertEqual([counts[key]["uploads"] for key in ("single", "burst", "fixed", "contended")],
                             [3, 24, 24, 24])

    def test_no_repeat_control(self):
        a, b = self.rows[1]["stops"]
        b[1:4] = a[1:4]
        with self.assertRaisesRegex(ValueError, "missing repeat"):
            validate(self.data)

    def test_body_position_must_advance(self):
        self.rows[1]["stops"][1][4] = 16384
        with self.assertRaisesRegex(ValueError, "positions"):
            validate(self.data)

    def test_count_box_at_site(self):
        self.rows[-1]["counters"][1] += 1
        with self.assertRaisesRegex(ValueError, "box count"):
            validate(self.data)

    def test_zero_control(self):
        self.rows[0]["counters"][1:3] = [1, 1]
        with self.assertRaisesRegex(ValueError, "first park"):
            validate(self.data)

    def test_order_and_completeness(self):
        self.rows.pop()
        with self.assertRaises(ValueError):
            validate(self.data)

    def test_detect_repeat_after_controls(self):
        _, runs = validate(self.data)
        sample = self.rows[-1]
        sample["counters"][1] += 2
        sample["counters"][2] += 1
        sample["counters"][3] += 1
        _, altered = validate(self.data)
        self.assertEqual(altered[0][sample["case"]]["repeats"], runs[0][sample["case"]]["repeats"] + 1)

    def test_paced_schedule_and_progress(self):
        path = Path(__file__).with_name("paired_gaps.json")
        data = json.loads(path.read_text())
        size, gaps = validate_paced(data)
        self.assertEqual(size, 296)
        self.assertEqual([g["repeats"] for g in gaps.values()], [0, 0, 5, 8])
        data["starts"][0][0]["gap_ms"] = 150
        with self.assertRaisesRegex(ValueError, "paced order"):
            validate_paced(data)
        data = json.loads(path.read_text())
        data["starts"][0][1]["counters"][4] = 65536
        with self.assertRaisesRegex(ValueError, "paced position"):
            validate_paced(data)
