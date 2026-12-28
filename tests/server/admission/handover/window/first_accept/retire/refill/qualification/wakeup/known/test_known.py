from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from . import build, compare, replay, returns
from .replay import HERE, base


def observed(phase):
    return next(r for r in base.read(HERE/"phase.jsonl")
                if r["policy"] == "wake_trace" and r["phase"] == phase and not r["paused"])


class Known(TestCase):
    def test_source(self):
        original = (build.trial.ROOT/"src/blood/room.blood").read_text()
        source = build.checked(build.trial.wakeup(build.trial.watcher(original)))
        # The first is the recorded watcher, the second starts from the source after #396.
        self.assertIn(sha256(source.encode()).hexdigest(),
                      ("5be96ae563665e71aa72a51ff6a52248d7935fdafc9b3d20c7ebcd2414fce252",
                       "1144a964952b0746e18e5e45ed046d90faeab6b8e743712c75b138ced8ce2c21"))
        self.assertIn(build.DECIDE, source)

    def test_results(self):
        out = StringIO()
        with redirect_stdout(out):
            failures = replay.review()
        self.assertEqual(failures, [
            ("first", (0, 8, 8, "whole", "wake"), ["admission deadline"]),
            ("controls", (0, "cost", "wake"), "a silent close"),
            ("phase", ("wake_trace", 40, True), [8]),
            ("phase-reverse", ("wake_trace", 40, True), [8])])
        self.assertIn("529 polls 11 hints 11 before timer", out.getvalue())

    def test_expired(self):
        row = observed(0)
        self.assertIsNone(replay.observe(row))
        with self.assertRaisesRegex(ValueError, "missing or repeated wake"):
            base.arrival(row)
        index = next(i for i, e in enumerate(row["events"]) if e[0] == "N")
        row["events"][index-1][3] += 1
        with self.assertRaisesRegex(ValueError, "expired fallback"):
            replay.observe(row)

    def test_early_without_hint(self):
        row = observed(20)
        row["events"] = [e for e in row["events"] if e[0] != "E"]
        with self.assertRaisesRegex(ValueError, "expired fallback"):
            replay.observe(row)

    def test_compare(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(compare.review(HERE/"compare.jsonl"), [
                ((0, 8, 8, "whole", "shipping"), [7]),
                ((1, 8, 8, "whole", "shipping"), [6, 7])])

    def test_compare_controls(self):
        for field, value, why in (("sha256", compare.PINS["nginx"], "changed binary"),
                                  ("reused", 7, "missing survivor"), ("closed", [0], "displacement")):
            rows = list(base.read(HERE/"compare.jsonl"))
            rows[0][field] = value
            with self.subTest(field=field), patch.object(base, "read", return_value=rows):
                with self.assertRaisesRegex(ValueError, why):
                    compare.review(None)

    def test_returning_clients(self):
        with redirect_stdout(StringIO()):
            rows = returns.review(HERE/"returns.jsonl")
        for name, checked, empty, pending in (("shipping", 1481, 0, 1), ("wake", 1442, 0, 1), ("nginx", 2197, 61, 0)):
            pair = [rows[8, 16, name, i] for i in (1, 2)]
            self.assertTrue(all(min(r["completed"]) > 0 for r in pair))
            self.assertEqual(sum(sum(r["completed"]) for r in pair), checked)
            self.assertEqual(sum(r["counts"].get("reuse_empty", 0) for r in pair), empty)
            self.assertEqual(sum(r["counts"].get("fresh_pending", 0) for r in pair), pending)

    def test_one_second_exactly_is_late(self):
        rows = list(base.read(HERE/"compare.jsonl"))
        trial = rows[7]
        last = trial["stamps"][-1]
        last[-1] = last[0] + 1000*base.MS
        trial["elapsed_ns"] += 1000*base.MS
        with patch.object(base, "read", return_value=rows), redirect_stdout(StringIO()):
            self.assertIn(((0, 8, 8, "whole", "wake"), [7]), compare.review(None))
