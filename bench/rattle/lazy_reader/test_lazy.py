"""Reject altered schedules, memory stages, boundaries and native pins."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from . import cost, steady, trial

HERE = Path(__file__).parent


class Cost(unittest.TestCase):
    def changed(self, why, mutate):
        rows = [json.loads(line) for line in (HERE/"cost.jsonl").read_text().splitlines()]
        mutate(rows[1])
        with trial.plan(), redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, why):
            cost.replay(map(json.dumps, rows))

    def test_stage(self):
        self.changed("map", lambda r: r["rest"]["maps"].pop())
        self.changed("rest", lambda r: r["rest"]["samples"][1].__setitem__(0, 249_999_999))
        self.changed("replies", lambda r: r["rest"].update(reused=999))
        self.changed("peers", lambda r: r["rest"]["selected"].pop())

    def test_body(self):
        self.changed("body", lambda r: r["bodies"][5].__setitem__(1, False))
        self.changed("body", lambda r: r["bodies"][4].__setitem__(0, 2047))
        self.changed("pin", lambda r: r.update(sha256=trial.baseline.FOLLOW))


class Steady(unittest.TestCase):
    def changed(self, why, **fields):
        rows = (HERE/"steady.jsonl").read_text().splitlines()
        row = json.loads(rows[4])
        self.assertEqual(row["arm"], "lazy4")
        row.update(fields)
        rows[4] = json.dumps(row)
        with trial.plan(), patch.object(steady.active, "ORDER", steady.ORDER):
            with self.assertRaisesRegex(ValueError, why):
                steady.read(rows)

    def test_prior(self):
        self.changed("binary", sha256=trial.baseline.FOLLOW)
        self.changed("order", arm="follow4")

    def test_bad_run(self):
        self.changed("preserved", failure="preserved")
        self.changed("capacity", registrations=[0, 0, 0, 1025])
        self.changed("missing replies", result=dict(status="ok", checked=1999))

    def test_rounds(self):
        with patch.object(steady.active, "ORDER", steady.ORDER):
            forward = list(steady.active.schedule())
            self.assertEqual(forward[::-1], list(steady.active.schedule(reverse=True)))
            self.assertEqual(len(forward), 72)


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
            row["server_sha"] = trial.pins.PINS["follow"]
            lines[3] = json.dumps(row)
            with self.assertRaisesRegex(ValueError, "launch"):
                trial.trial.read(lines)
