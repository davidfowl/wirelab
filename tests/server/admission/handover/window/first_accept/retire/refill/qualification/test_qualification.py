from contextlib import redirect_stdout
from io import StringIO
import unittest

from tests.server.admission.handover.window import preimage
from . import production, replay


class FullWorkspace(unittest.TestCase):
    def test_watch(self):
        original = preimage.source(preimage.ROOM)
        simple = production.watcher(original)
        combined = production.combined(original)
        for name in ("retirement_budget", "give_up", "accept_some", "make_room"):
            self.assertEqual(production.function(simple, name), production.function(combined, name))
        self.assertNotIn("mode", production.function(simple, "protected_wait"))
        with self.assertRaisesRegex(ValueError, "different initial watcher"):
            production.watcher(original + " ")

    def test_deadlines(self):
        for series, expected in (("first", [5, 6, 7]), ("repeat", [7])):
            row = next(r for r in replay.read(replay.HERE/f"{series}.jsonl")
                       if r.get("policy") == "joint" and r.get("slots") == 8)
            self.assertEqual(replay.audit(row, (0, 8, 8, "whole", "joint"), replay.BUILDS.copy()),
                             ["admission deadline"])
            self.assertEqual([i for i, (a, _, b) in enumerate(row["stamps"]) if b-a >= replay.WINDOW], expected)
            row["reused"] -= 1
            with self.assertRaisesRegex(ValueError, "missing survivor"):
                replay.audit(row, (0, 8, 8, "whole", "joint"), replay.BUILDS.copy())

    def test_aborted(self):
        observations = [r for r in replay.read(replay.HERE/"first.jsonl") if r.get("waiting") == 1]
        self.assertEqual(len(observations), 2)
        for row in observations:
            attempt = (0, 512, 1, "whole", row["policy"])
            self.assertEqual(replay.audit(row, attempt, replay.BUILDS.copy()),
                             ["ValueError: incumbent ended before pressure"])
            row["server_ns"] = 0
            with self.assertRaisesRegex(ValueError, "failed setup"):
                replay.audit(row, attempt, replay.BUILDS.copy())

    def test_previous_misses(self):
        with redirect_stdout(StringIO()):
            issues = [failure for name in ("first", "repeat")
                      for failure in replay.series(replay.HERE, name, replay.BUILDS.copy())]
            self.assertEqual(replay.original(replay.HERE, "controls", replay.BUILDS.copy()), [])
        self.assertEqual(len(issues), 9)
        self.assertEqual(sum(issue[5] == "joint" for issue in issues), 3)

    def test_repeat_keeps_the_wrong_set(self):
        row = next(r for r in replay.read(replay.HERE/"repeat.jsonl")
                   if r.get("policy") == "plain" and r.get("waiting") == 1)
        self.assertEqual(row["closed"], [*range(63), 64])
        self.assertEqual(replay.audit(row, (0, 512, 1, "whole", "plain"), replay.BUILDS.copy()),
                         ["wrong set of closed clients", "excess retirements"])

    def test_isolated(self):
        with redirect_stdout(StringIO()):
            failures = replay.series(replay.HERE, "isolated", replay.BUILDS.copy())
        self.assertEqual(len(failures), 3)
        self.assertTrue(all(issue[5] == "plain" for issue in failures))

    def test_no_substitution(self):
        row = replay.read(replay.HERE/"first.jsonl")[0]
        row["sha256"] = replay.BUILDS["joint"]
        with self.assertRaisesRegex(ValueError, "different program"):
            replay.audit(row, ("shift", "plain"), replay.BUILDS.copy())
