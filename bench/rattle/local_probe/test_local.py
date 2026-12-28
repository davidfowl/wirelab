"""Change the owner, worker, outcome and build to test the comparison."""
import json
from pathlib import Path
import unittest

from . import marks, trial

HERE = Path(__file__).parent
REMOTE = "poll 4 1 6 neighbor guest"
HOME = "poll 4 1 4 home guest"
DIRECT = "poll 4 1 4 probe guest"


class Opportunity(unittest.TestCase):
    def test_previous_build_rejected(self):
        marks.count([REMOTE, DIRECT], False)
        with self.assertRaisesRegex(ValueError, "wrong opportunity"):
            marks.count([REMOTE, DIRECT], True)
        marks.count([REMOTE, HOME], True)
        with self.assertRaisesRegex(ValueError, "wrong opportunity"):
            marks.count([REMOTE, HOME], False)

    def test_consecutive_checks_need_local_takes(self):
        marks.count([HOME, DIRECT, DIRECT], True)
        for replacement in ("empty", "stale", "listen"):
            with self.assertRaisesRegex(ValueError, "wrong opportunity"):
                marks.count([HOME, DIRECT.replace("guest", replacement), DIRECT], True)

    def test_lost_check_or_different_worker(self):
        with self.assertRaisesRegex(ValueError, "wrong opportunity"):
            marks.count([HOME, HOME], True)
        with self.assertRaisesRegex(ValueError, "wrong opportunity"):
            marks.count([REMOTE, "poll 4 0 4 wait guest", DIRECT], True)
        with self.assertRaisesRegex(ValueError, "dedicated worker"):
            marks.count(["poll 4 0 4 probe guest"], True)

    def test_boundary_and_reset(self):
        # A first probe may follow an unobserved warmup take.
        marks.count([DIRECT, "poll 4 1 4 wait empty", HOME], True)
        with self.assertRaisesRegex(ValueError, "target"):
            marks.count(["poll 4 1 6 probe guest"], True)

    def test_preserved_samples(self):
        with trial.plan(), (HERE/"marks.jsonl").open() as stream:
            groups = marks.read(stream)
        for key, total in groups.items():
            if key[1] == "local":
                self.assertEqual(sum(total["after_neighbor", r] for r in marks.marks.RESULTS), 0)
                self.assertGreater(total["neighbor", "guest"], 0)
        self.assertEqual(groups["single", "probe"]["after_neighbor", "empty"], 349)
        self.assertEqual(groups["single", "local"]["probe", "empty"], 12)
        self.assertEqual(marks.completed_calls(groups["single", "local"]), 4721)
        self.assertEqual(marks.completed_calls(groups["spread", "local"]), 4062)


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
            row = json.loads(lines[1])
            row["server_sha"] = trial.pins.PINS["probe"]
            lines[1] = json.dumps(row)
            with self.assertRaisesRegex(ValueError, "launch"):
                trial.trial.read(lines)
