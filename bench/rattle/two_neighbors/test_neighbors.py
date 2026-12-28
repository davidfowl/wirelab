"""Change one route, tag, take or build to check the evidence."""
import json
from pathlib import Path
import unittest

from . import marks, trial

HERE = Path(__file__).parent
BACK = "poll 4 1 6 back guest"


class Ring(unittest.TestCase):
    def setUp(self):
        self.row = json.loads((HERE/"terminal.json").read_text())

    def test_all_routes_exercised(self):
        totals, edges = trial.check_terminal(self.row)
        self.assertEqual(totals, dict(sit=35, leave=45))
        self.assertEqual(len(edges), 8)
        self.assertEqual({tag for _, _, tag in edges}, {2, 3})

    def test_clockwise_only(self):
        self.row["events"] = [line for line in self.row["events"] if line.split()[3] == "2"]
        with self.assertRaisesRegex(ValueError, "missing second direction"):
            trial.check_terminal(self.row)

    def test_conflicts(self):
        trial.ring({(4, 6, 2), (4, 8, 3)})
        with self.assertRaisesRegex(ValueError, "inconsistent ring"):
            trial.ring({(4, 6, 2), (4, 8, 2)})
        with self.assertRaisesRegex(ValueError, "identity"):
            trial.ring({(4, 6, 1)})

    def test_duplicate_take(self):
        self.row["events"].append(self.row["events"][0])
        with self.assertRaisesRegex(ValueError, "duplicate token"):
            trial.check_terminal(self.row)


class Marks(unittest.TestCase):
    def test_back_never_earns(self):
        marks.count([BACK, "poll 4 1 4 home guest"], True)
        with self.assertRaisesRegex(ValueError, "wrong opportunity"):
            marks.count([BACK, "poll 4 1 4 probe guest"], True)

    def test_no_back(self):
        with self.assertRaisesRegex(ValueError, "extra neighbor"):
            marks.count([BACK], False)
        with self.assertRaisesRegex(ValueError, "dedicated worker"):
            marks.count([BACK.replace("4 1", "4 0")], True)
        with self.assertRaisesRegex(ValueError, "target"):
            marks.count([BACK.replace("6", "4")], True)

    def test_conflicting_back(self):
        with self.assertRaisesRegex(ValueError, "inconsistent ring"):
            marks.count([BACK, BACK.replace("6", "8")], True)


class Pin(unittest.TestCase):
    def test_rotations(self):
        with trial.plan():
            forward = list(trial.trial.schedule())
            self.assertEqual(forward[::-1], list(trial.trial.schedule(reverse=True)))
            for i in range(8):
                self.assertEqual(set(trial.ORDER), {arm for _, arm in forward[i::8]})

    def test_previous_build_pin_fails(self):
        with trial.plan():
            lines = (HERE/"forward.jsonl").read_text().splitlines()
            trial.trial.read(lines)
            row = json.loads(lines[3])
            row["server_sha"] = trial.pins.PINS["local"]
            lines[3] = json.dumps(row)
            with self.assertRaisesRegex(ValueError, "launch"):
                trial.trial.read(lines)
