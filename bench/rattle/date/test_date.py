"""Reject altered schedules, dates, statuses and native pins."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from . import diagnostic, steady, trial, wire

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


class Diagnostic(unittest.TestCase):
    @staticmethod
    def row():
        return json.loads((HERE/"diagnostic.json").read_text())

    @staticmethod
    def replace(row, index, value):
        start = 0 if index == 0 else row["ends"][index-1]
        end = row["ends"][index]
        row["stderr"] = row["stderr"][:start] + value + row["stderr"][end:]
        for i in range(index, len(row["ends"])):
            row["ends"][i] += len(value) - (end-start)

    def test_observed(self):
        row = self.row()
        self.assertEqual(sum(g["hit"] + g["miss"] for g in diagnostic.check(row).values()), 96)
        row["sha256"] = trial.CACHED
        with self.assertRaisesRegex(ValueError, "pin"):
            diagnostic.check(row)

    def test_bypass(self):
        # A caller skips the cache for a correct response. Remove only its
        # marker, keeping all header bytes and later trace boundaries valid.
        row = self.row()
        self.replace(row, 1, "")
        wire.check(row["samples"])
        with self.assertRaisesRegex(ValueError, "missing branch"):
            diagnostic.check(row)

    def test_branch(self):
        row = self.row()
        line = row["stderr"].splitlines(keepends=True)[0]
        self.replace(row, 0, line.replace("miss", "hit"))
        with self.assertRaisesRegex(ValueError, "hit before miss"):
            diagnostic.check(row)
        self.replace(row, 0, "date 0 miss\n")
        with self.assertRaisesRegex(ValueError, "sampled second"):
            diagnostic.check(row)
        self.replace(row, 0, line + line)
        with self.assertRaisesRegex(ValueError, "one mark"):
            diagnostic.check(row)

    def test_repeated_format(self):
        row = self.row()
        for i, line in enumerate(row["stderr"].splitlines(keepends=True)):
            self.replace(row, i, line.replace("hit", "miss"))
        with self.assertRaisesRegex(ValueError, "worker bound"):
            diagnostic.check(row)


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
