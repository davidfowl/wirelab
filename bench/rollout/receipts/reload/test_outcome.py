"""Offline checks for one reload followed by a rollback."""
import json
from pathlib import Path
import unittest

from .outcome import recordings, validate


def recording():
    rows = [
        dict(version="o", ready=10, stop=85, exit=90, drained=True, calls=3, posts=[1]),
        dict(version="n", ready=30, stop=185, exit=190, drained=True, calls=5, posts=[2]),
        dict(version="o", ready=130, stop=220, exit=230, drained=True, calls=3, posts=[]),
    ]
    switches = [
        dict(held=t + 20, reload=t + 40, fresh=t + 50, released=t + 60,
             exited=t + 80, stopped=t + 90, reply=t + 100, idle=t + 45,
             graceful=True, code=0)
        for t in (0, 100)
    ]
    return dict(rows=rows, switches=switches, connections=6, attempts=8)


class Saved(unittest.TestCase):
    def test_release_pairs(self):
        trace = Path(__file__).resolve().parents[4] / "spec/vigil/traces/origin_retirement.trace"
        self.assertEqual(recordings(), trace.read_text())

    def test_two_worker_pairs(self):
        trace = Path(__file__).resolve().parents[4] / "spec/vigil/traces/worker_retirement.trace"
        self.assertEqual(recordings(2), trace.read_text())

    def test_linger_control(self):
        here = Path(__file__).parent
        default = json.loads((here / "dotnet.json").read_text())
        control = json.loads((here / "control.json").read_text())
        validate(control)
        for field in ("server", "nginx", "builds"):
            self.assertEqual(default[field], control[field])
        for original, changed in zip(default["switches"], control["switches"], strict=True):
            self.assertLess(changed["exited"] - changed["released"], original["exited"] - original["released"])


class Reload(unittest.TestCase):
    def test_roll_forward_and_back(self):
        validate(recording())
        result = recording()
        result["rows"][0]["stop"] = result["switches"][0]["exited"]
        validate(result)

    def test_incomplete_rehearsal(self):
        for field in ("rows", "switches"):
            with self.subTest(field=field):
                result = recording()
                result[field].pop()
                with self.assertRaises(ValueError):
                    validate(result)
        for field in ("connections", "attempts"):
            with self.subTest(field=field):
                result = recording()
                result[field] -= 1
                with self.assertRaises(ValueError):
                    validate(result)

    def test_receipt_identity_and_count(self):
        for posts in (([], [2], []), ([1], [2, 2], []), ([1], [1], []),
                      ([2], [1], []), ([], [2], [1])):
            with self.subTest(posts=posts):
                result = recording()
                for row, receipts in zip(result["rows"], posts, strict=True):
                    row["posts"] = receipts
                with self.assertRaises(ValueError):
                    validate(result)

    def test_generation_reports(self):
        for index, change in ((2, dict(version="n")), (1, dict(calls=4)),
                              (0, dict(drained=False)), (2, dict(stop=231)),
                              (0, dict(ready=21)), (2, dict(ready=141))):
            with self.subTest(index=index, change=change):
                result = recording()
                result["rows"][index].update(change)
                with self.assertRaises(ValueError):
                    validate(result)

    def test_origin_retirement(self):
        for index in (0, 1):
            for field, event in (("stop", "exited"), ("exit", "stopped")):
                with self.subTest(index=index, field=field):
                    result = recording()
                    result["rows"][index][field] = result["switches"][index][event] - 1
                    with self.assertRaises(ValueError):
                        validate(result)

    def test_worker_exit(self):
        for index in (0, 1):
            for change in (dict(code=1), dict(graceful=False)):
                with self.subTest(index=index, change=change):
                    result = recording()
                    result["switches"][index].update(change)
                    with self.assertRaises(ValueError):
                        validate(result)

    def test_handoff_needs_a_fresh_reply_before_release(self):
        for fresh in (None, 0, 50.5, 61):
            with self.subTest(fresh=fresh):
                result = recording()
                result["switches"][0]["fresh"] = fresh
                with self.assertRaises(ValueError):
                    validate(result)

    def test_reversed_observations(self):
        for change in (dict(held=41), dict(released=81), dict(reply=89),
                       dict(idle=39), dict(idle=51), dict(reply=121)):
            with self.subTest(change=change):
                result = recording()
                result["switches"][0].update(change)
                with self.assertRaises(ValueError):
                    validate(result)


class TwoWorkers(unittest.TestCase):
    def test_only_the_last_worker_can_have_the_held_post(self):
        result = dict(recording(), workers=2)
        for i, step in enumerate(result["switches"]):
            step.update(first=step["reload"] + 2, first_worker=i, upload_worker=1 - i)
        validate(result)
        for index, step in enumerate(result["switches"]):
            for key, value in (("first_worker", None), ("upload_worker", index), ("first_worker", False),
                               ("first", step["reload"]), ("first", step["fresh"])):
                with self.subTest(index=index, key=key), self.assertRaises(ValueError):
                    altered = result["switches"].copy()
                    altered[index] = dict(step, **{key: value})
                    validate(dict(result, switches=altered))
        for width in (1, 3, True):
            with self.subTest(width=width), self.assertRaises(ValueError):
                validate(dict(result, workers=width))
