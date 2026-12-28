from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase

from tests.server.admission.handover.window import preimage
from . import build, replay


def held():
    return next(r for r in replay.read(replay.HERE / "first.jsonl") if r["policy"] == "fresh_hold_trace")


class PollClock(TestCase):
    def test_live_refresh(self):
        live = (preimage.ROOT / preimage.ROOM).read_text()
        watch = live.split("priv fn keep_watch(", 1)[1].split("\npriv fn ", 1)[0]
        self.assertEqual(watch.count(build.REFRESH), 1)

    def test_source(self):
        source = build.watcher(preimage.source(preimage.ROOM))
        self.assertEqual(build.adjust(source, "fresh"), source)
        for arm in ("early", "fresh"):
            plain = build.adjust(source, arm)
            self.assertEqual(plain.count(build.REFRESH.splitlines()[0]), 1)
            self.assertEqual(plain.count(build.REFRESH), int(arm == "fresh"))
            self.assertEqual(build.adjust(source, arm + "_hold").replace("\n" + build.HOLD, ""), plain)

    def test_archive(self):
        out = StringIO()
        with redirect_stdout(out):
            failures = replay.review(replay.HERE)
        self.assertIn("185 finite waits checked", out.getvalue())
        self.assertEqual(len(failures), 11)
        for series in ("first", "reverse"):
            self.assertIn((series, "early_hold", 8, "by receipt"), failures)
        self.assertIn(("first", "fresh_hold_trace", 8, "by accept"), failures)
        self.assertIn(("reverse", "early_hold_trace", 6, "by worker"), failures)
        self.assertIn(("reverse", "fresh_hold_trace", 8, "by receipt"), failures)

    def test_charge_work_twice(self):
        row = held()
        notice = next(e[1] for e in row["events"] if e[0] == "N")
        poll = next(e for e in row["events"] if e[:2] == ["P", notice])
        poll[4] = replay.GRACE
        with self.assertRaisesRegex(ValueError, "invalid poll"):
            list(replay.trace(row, []))

    def test_wrong_guest(self):
        row = held()
        next(e for e in row["events"] if e[0] == "R")[2] += 1
        with self.assertRaisesRegex(ValueError, "wrong incumbent"):
            list(replay.trace(row, []))

    def test_missing_worker(self):
        row = held()
        row["events"].remove(next(e for e in row["events"] if e[0] == "W"))
        with self.assertRaisesRegex(ValueError, "worker identity"):
            list(replay.trace(row, []))

    def test_boundary(self):
        row = held()
        start, _, _ = row["stamps"][0]
        row["stamps"][0][2] = start + replay.WINDOW
        args = row, (0, 8, 8, "whole", row["policy"]), replay.BUILDS.copy()
        self.assertIn(0, replay.verify(*args))
        row["stamps"][0][2] -= 1
        self.assertNotIn(0, replay.verify(*args))

    def test_unobserved_time(self):
        row = held()
        # Time inside a poll that wakes early can be reassigned to the
        # gap before the next scan. There is no intervening CPU trace.
        event = next(e for e in row["events"] if e[0] == "P" and e[6] > e[5] + 1)
        original = list(replay.trace(row, []))
        event[6] -= 1
        self.assertEqual(original, list(replay.trace(row, [])))
