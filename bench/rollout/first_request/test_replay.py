from contextlib import redirect_stdout
from io import StringIO
import json
import unittest

from ..receipts.replay import read
from .history import SAMPLES as PREVIOUS
from .replay import SAMPLES, RACES, classify, continuity, report, verify


def sample(name, primed=False):
    path = SAMPLES / ("blood-primed.jsonl" if primed else "blood.jsonl")
    return next(row for row in map(json.loads, path.read_text().splitlines()[1:]) if row["schedule"] == name)


class FirstGetTests(unittest.TestCase):
    def test_archived_misses(self):
        expected = {"blood": (9, 16), "csharp": (20, 20), "rattle": (10, 19),
                    "blood-primed": (14, 14), "csharp-primed": (19, 18), "rattle-primed": (8, 14)}
        self.assertEqual({path.stem for path in SAMPLES.glob("*.jsonl")}, set(expected))
        for name, lost in expected.items():
            with self.subTest(run=name):
                path = SAMPLES / (name + ".jsonl")
                original = read(PREVIOUS / (name.split("-")[0] + ".jsonl"))
                header, *rows = map(json.loads, path.read_text().splitlines())
                self.assertEqual(header, {k: original[k] for k in ("server", "builds")})
                self.assertTrue(all(("marker" in row) == name.endswith("-primed") for row in rows))
                server, totals = verify(path)
                for race, missed in zip(RACES, lost):
                    self.assertEqual(totals[race, "no dispatch"], missed)
                    self.assertEqual(totals[race, "answered"], 20 - missed)
                for schedule, outcome in (("partial", "incomplete"), ("baseline", "answered"),
                                          ("continued", "answered"), ("drop", "dispatched without reply")):
                    self.assertEqual(totals[schedule, outcome], 2)
                with redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, "no dispatch"):
                    report((server, totals))

    def test_withheld_first_reply_fails_continuity(self):
        for primed in (False, True):
            row = sample("drop", primed)
            with self.assertRaisesRegex(ValueError, "dispatched without reply"):
                continuity(classify(row))
            del row["ns"]["client_eof"]
            with self.assertRaisesRegex(ValueError, "out-of-order"):
                classify(row)

    def test_missing_granted_reply(self):
        row = sample("continued")
        row["wire"] = ""
        del row["ns"]["first_byte"]
        with self.assertRaisesRegex(ValueError, "admitted request lost"):
            classify(row)

    def test_dispatch_after_partial_head(self):
        row = sample("partial", True)
        row["calls"] += 1
        with self.assertRaisesRegex(ValueError, "partial head"):
            classify(row)

    def test_wrong_body_length(self):
        row = sample("baseline")
        row["wire"] = row["wire"][:-1]
        with self.assertRaisesRegex(ValueError, "wrong GET"):
            classify(row)

    def test_marker_does_not_answer_first_get(self):
        row = sample("baseline", True)
        row["wire"] = row["marker"]
        with self.assertRaisesRegex(ValueError, "wrong GET"):
            classify(row)

    def test_wrong_send_order(self):
        row = sample("send-first")
        row["ns"]["sent"] = row["ns"]["signalled"] + 1
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            classify(row)

    def test_missing_accept_observation(self):
        row = sample("baseline")
        del row["ns"]["dequeued"]
        with self.assertRaisesRegex(ValueError, "out-of-order"):
            classify(row)
