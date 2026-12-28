"""Reject altered schedules, dates, statuses and native pins."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from . import steady, trial, wire

HERE = Path(__file__).parent


class Wire(unittest.TestCase):
    def changed(self, why, mutate):
        rows = [json.loads(line) for line in (HERE/"wire.jsonl").read_text().splitlines()]
        mutate(rows[1])
        with trial.plan(), redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, why):
            wire.replay(map(json.dumps, rows))

    def test_date(self):
        self.changed("one date", lambda r: r["samples"][0][5].append("duplicate"))
        self.changed("one date", lambda r: r["samples"][0][5].clear())
        self.changed("wrong date", lambda r: r["samples"][0].__setitem__(5, r["samples"][-1][5]))
        self.changed("wrong date", lambda r: r["samples"][1].__setitem__(5, ["Thu, 01 Jan 1970 00:00:00 UTC"]))

    def test_replay_cannot_identify_cache_hits(self):
        # A correct uncached rendering is wire-compatible. The samples
        # are changed in memory only. This demonstrates a checker limit.
        rows = [json.loads(line) for line in (HERE/"wire.jsonl").read_text().splitlines()]
        rows[1]["samples"] = rows[0]["samples"]
        with trial.plan(), redirect_stdout(StringIO()):
            wire.replay(map(json.dumps, rows))

    def test_structure(self):
        self.changed("order", lambda r: r["samples"][0].__setitem__(2, 404))
        self.changed("interval", lambda r: r["samples"][0].__setitem__(4, 0))
        self.changed("pin", lambda r: r.update(sha256=trial.PLAIN))
        self.changed("abort", lambda r: r.update(failure="abort"))


class Steady(unittest.TestCase):
    def test_previous_order(self):
        # Historical rows stay in their original order and retain all hashes.
        rows = (HERE.parent/"lazy_reader/steady.jsonl").read_text().splitlines()
        with trial.plan(), patch.object(steady.active, "ORDER", steady.ORDER):
            with self.assertRaisesRegex(ValueError, "order"):
                steady.read(rows)

    def test_preserve(self):
        with self.assertRaisesRegex(ValueError, "preserved"):
            steady.read([json.dumps({"failure": "preserved"})])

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
            lines = (HERE.parent/"lazy_reader/forward.jsonl").read_text().splitlines()
            with self.assertRaisesRegex(ValueError, "launch"):
                trial.trial.read(lines)
