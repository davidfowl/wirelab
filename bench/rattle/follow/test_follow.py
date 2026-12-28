"""Change one decision, deadline trigger or pin in the observed paths."""
import json
from pathlib import Path
import unittest

from . import marks, trial

HERE = Path(__file__).parent
FIRST = "poll 4 1 6 neighbor guest"
FOLLOW = "poll 4 1 6 follow guest"
HOME = "poll 4 1 4 home guest"
PROBE = "poll 4 1 4 probe guest"


class Turn(unittest.TestCase):
    def test_one_follow_only(self):
        marks.count([FIRST, FOLLOW, FIRST, FOLLOW], True)
        with self.assertRaisesRegex(ValueError, "wrong follow"):
            marks.count([FIRST, FOLLOW, FOLLOW], True)
        with self.assertRaisesRegex(ValueError, "wrong follow"):
            marks.count([FIRST, HOME], True)
        marks.count([FIRST, HOME], False)
        with self.assertRaisesRegex(ValueError, "unexpected follow"):
            marks.count([FIRST, FOLLOW], False)

    def test_owner(self):
        with self.assertRaisesRegex(ValueError, "inconsistent ring"):
            marks.count([FIRST, FOLLOW.replace("6", "7")], True)
        with self.assertRaisesRegex(ValueError, "target"):
            marks.count([FIRST, FOLLOW.replace("6", "4")], True)
        with self.assertRaisesRegex(ValueError, "dedicated worker"):
            marks.count([FIRST, FOLLOW.replace("4 1", "4 0")], True)

    def test_empty_or_lost(self):
        for outcome in ("empty", "stale", "listen", "bell"):
            with self.assertRaisesRegex(ValueError, "wrong follow"):
                marks.count([FIRST.replace("guest", outcome), FOLLOW], True)
            with self.assertRaisesRegex(ValueError, "wrong follow"):
                marks.count([FIRST, FOLLOW.replace("guest", outcome), FOLLOW], True)

    def test_own_credits(self):
        marks.count([HOME, "poll 6 1 8 neighbor guest", PROBE], True)
        marks.count([FIRST, "poll 4 0 4 wait guest", FOLLOW], True)
        with self.assertRaisesRegex(ValueError, "wrong opportunity"):
            marks.count([FIRST, FOLLOW, PROBE], True)
        with self.assertRaisesRegex(ValueError, "wrong follow"):
            marks.count([HOME, FOLLOW], True)

    def test_window(self):
        # The start and end are censored. Internal decisions must agree.
        totals = marks.count([FOLLOW, FIRST, FOLLOW, HOME, PROBE], True)
        self.assertEqual(marks.completed_calls(totals), 7)
        totals = marks.count([FIRST, FOLLOW.replace("guest", "empty"), FIRST], True)
        self.assertEqual(marks.completed_calls(totals), 5)

    def test_previous_build_cannot_supply_trace(self):
        with trial.plan(), (HERE/"marks.jsonl").open() as stream:
            groups = marks.read(stream)
        for shape in ("single", "spread"):
            self.assertGreater(groups[shape, "follow"]["follow", "guest"], 0)
            self.assertEqual(groups[shape, "local"]["follow", "guest"], 0)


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
