"""Retained controls for the path, preceding owner and binary pins."""
import json
from pathlib import Path
import unittest

from . import marks, trial


HERE = Path(__file__).parent


class Marks(unittest.TestCase):
    def test_two_workers_dont_share_a_credit(self):
        events = ["poll 4 1 6 neighbor guest", "poll 4 0 4 wait guest", "poll 4 1 4 probe empty"]
        self.assertEqual(marks.count(events, True)["after_neighbor", "empty"], 1)
        with self.assertRaisesRegex(ValueError, "unearned probe"):
            marks.count(events + [events[1], events[2]], True)

    def test_skipped_opportunity(self):
        with self.assertRaisesRegex(ValueError, "missed probe"):
            marks.count(["poll 4 1 6 neighbor guest", "poll 4 1 4 home guest"], True)

    def test_dedicated_and_disabled(self):
        with self.assertRaisesRegex(ValueError, "dedicated worker"):
            marks.count(["poll 4 0 6 neighbor guest"], True)
        with self.assertRaisesRegex(ValueError, "disabled probe"):
            marks.count(["poll 4 1 4 probe guest"], False)

    def test_wrong_room(self):
        with self.assertRaisesRegex(ValueError, "target"):
            marks.count(["poll 4 1 6 probe guest"], True)
        with self.assertRaisesRegex(ValueError, "two sources"):
            marks.count(["poll 4 1 6 neighbor guest", "poll 5 1 6 neighbor guest"], True)

    def test_error_is_not_an_empty_wait(self):
        with self.assertRaisesRegex(ValueError, "wait error"):
            marks.count(["poll 4 1 4 home error"], True)

    def test_after_home_and_after_neighbor(self):
        with (HERE/"marks.jsonl").open() as stream:
            groups = marks.read(stream)
        for shape, expected in (("single", (646, 10, 0, 725)), ("spread", (316, 29, 12, 135))):
            counts = groups[shape, True]
            local = [counts["after_home", outcome] + counts["after_probe", outcome]
                     for outcome in ("guest", "empty")]
            self.assertEqual((*local, counts["after_neighbor", "guest"],
                               counts["after_neighbor", "empty"]), expected)


class Active(unittest.TestCase):
    def test_order(self):
        with trial.plan():
            runs = list(trial.trial.schedule())
            self.assertEqual(runs[::-1], list(trial.trial.schedule(True)))
            for i in range(8):
                self.assertEqual(set(trial.ORDER), {name for _, name in runs[i::8]})

    def test_swapped_build(self):
        with trial.plan():
            lines = (HERE/"forward.jsonl").read_text().splitlines()
            trial.trial.read(lines)
            row = json.loads(lines[3])
            row["server_sha"] = trial.pins.PINS["reserve"]
            lines[3] = json.dumps(row)
            with self.assertRaisesRegex(ValueError, "launch"):
                trial.trial.read(lines)
