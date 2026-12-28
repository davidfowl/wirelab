"""Negative controls for the public adapter and deferred notification."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from . import build, launch, model, news, public


class Checks(unittest.TestCase):
    def test_wrong_shape(self):
        for args in (("3", "0", "8"), ("2", "1", "8"), ("1", "0", "9")):
            watches, address, cap = args
            with self.assertRaises(ValueError):
                launch.launch("unused", watches, "0", address, cap)

    def test_busy_deadline(self):
        def check(name):
            public.idle_slots.busy(1234, 8)

        with patch.object(public.idle_slots, "check", check):
            for elapsed in (0.999999, 1.0, 1.000001):
                with patch.object(public.idle_slots, "busy", return_value=(elapsed, 0)):
                    if elapsed < 1:
                        public.public(Path("unused"))
                    else:
                        with self.assertRaisesRegex(ValueError, "busy deadline"):
                            public.public(Path("unused"))

    def test_only_head(self):
        src = subprocess.check_output(["git", "show", build.spacing.BASE + ":src/blood/idle.blood"],
                                      text=True, cwd=build.spacing.ROOT)
        changed = news.retry(src)
        self.assertEqual(src.count("forget_news(listener.room, place)"), 2)
        self.assertEqual(changed.count("forget_news(listener.room, place)"), 1)
        self.assertIn(src[src.index("priv const LARGE_REPLY_BYTES"):], changed)
        self.assertIn("if retried || !take_news(listener.room, place) { break }", changed)
        with self.assertRaises(ValueError):
            news.retry(changed)

    def test_ready_race(self):
        model.check("guarded", module="News")
        for mode in ("late", "erase"):
            model.check(mode, 'stage = "seat"', "data = 1", module="News")

    def test_next_pressure_scan(self):
        from . import fixed, pace, test_turn
        source = pace.pace(fixed.fix((test_turn.HERE / "directory.blood.in").read_text()))
        room = build.switch(subprocess.check_output(
            ["git", "show", build.spacing.BASE + ":src/blood/room.blood"], text=True,
            cwd=build.spacing.ROOT), same=True, trace=False)
        helper = test_turn.boundary.function(room, "next_idle_check")
        cases = """
priv fn cadence(dir: view Directory) {
    publish_in(dir, 0, 1, 0, NEVER)
    let (busy, when) = reserve_turn(dir, 0, 1, 100000000, 0, true)
    assert busy == NEVER && when == 200000000
    publish_in(dir, 0, 1, 0, 10000000)
    dir.gate.with { turn => turn.moved = 120000000 }
    let (waiting, wake) = reserve_turn(dir, 0, 1, 910000000, 0, true)
    assert waiting == NEVER && wake == 935000000
    let (notice, fast) = reserve_turn(dir, 0, 1, wake, 0, true)
    assert notice == NEVER && fast == 0
    let (place, _) = reserve_turn(dir, 0, 1, wake + GRACE_NS, 0, true)
    assert place == 0
}

test "bounded sleep" {
    let group = directory(1, 1)
    defer close_directory(move group)
    group.with { dir => cadence(dir) }
}
"""
        with patch.object(test_turn, "CASES", cases):
            status, log = test_turn.run(source, helper)
            self.assertEqual(status, 0, log)
            coarse = source.replace("next_idle_check(now - pick.oldest)", "CROWD_INTERVAL_NS")
            status, log = test_turn.run(coarse, helper)
            self.assertEqual(status, 1, log)
            self.assertIn("assertion_failed in wire:cadence", log)
