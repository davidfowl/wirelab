"""Preserve the missed intervention and the failure without tracing."""
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase

from .replay import HERE, INLINE, MS, old, replay, rows, trial


def sample(suffix="_trace", mode="events"):
    return next(r for r in rows(HERE/(mode+".jsonl"))
                if (r["arm"], r["delay"]) == (INLINE+suffix, 0))


def check(row):
    return trial(row, row["arm"], row["delay"])


class Refill(TestCase):
    def test_retry_boundary(self):
        r = sample()
        event = next(e for e in r["events"] if e[0] == "I")
        event[4] = event[2]
        self.assertTrue(check(r)["passed"])
        event[4] += 1
        with self.assertRaisesRegex(ValueError, "retry window"):
            check(r)

    def test_deadline_refresh(self):
        r = sample()
        event = next(e for e in r["events"] if e[0] == "I")
        event[7] = event[6]
        with self.assertRaisesRegex(ValueError, "header deadline"):
            check(r)

    def test_earlier_deadline_can_mask_stale_table(self):
        r = sample()
        event = [e for e in r["events"] if e[0] == "I"][1]
        self.assertEqual(event[6], event[7])
        self.assertTrue(check(r)["passed"])

    def test_clock_source(self):
        r = sample()
        next(e for e in r["events"] if e[0] == "I")[2] = 1
        with self.assertRaisesRegex(ValueError, "different clock sample"):
            check(r)

    def test_impossible_deadline(self):
        for field in (6, 7):
            r = sample()
            next(e for e in r["events"] if e[0] == "I")[field] = 1
            with self.assertRaisesRegex(ValueError, "header deadline"):
                check(r)

    def test_duplicate_owner_with_matching_grant(self):
        r = sample()
        joins, pops, grants = ([e for e in r["events"] if e[0] == tag] for tag in "JPG")
        joins[1][1:3] = joins[2][1:3]
        pops[1][1:3] = pops[2][1:3]
        grants[2][2] = grants[3][2]
        with self.assertRaisesRegex(ValueError, "duplicate owner"):
            check(r)

    def test_join_after_pop(self):
        r = sample()
        next(e for e in r["events"] if e[0] == "J")[-1] += 10000*MS
        with self.assertRaisesRegex(ValueError, "join after pop"):
            check(r)

    def test_skip_without_grant(self):
        r = sample()
        next(e for e in r["events"] if e[0] == "K")[1] = 0
        with self.assertRaisesRegex(ValueError, "fresh grant"):
            check(r)

    def test_missing_watch_events(self):
        r = sample()
        r["events"] = [e for e in r["events"] if e[0] not in ("I", "K")]
        with self.assertRaisesRegex(ValueError, "missing refill"):
            check(r)

    def test_no_intervention(self):
        r = sample("_delay")
        result = check(r)
        self.assertTrue(result["missed"])
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["samples"]["vacancy to accept"]), 7)
        self.assertLess(sum(e[0] == "J" for e in r["events"]), 7)
        with self.assertRaisesRegex(ValueError, "expected one event"):
            old.verify(dict(r, events=[e for e in r["events"] if e[0] not in ("I", "K")]))

    def test_removed_intervention(self):
        r = sample("_delay", "backwards")
        r["events"] = [e for e in r["events"] if e[0] != "S"]
        with self.assertRaisesRegex(ValueError, "lost stall"):
            check(r)

    def test_ordinary_failure(self):
        result = check(sample("", "backwards"))
        self.assertFalse(result["passed"])
        self.assertEqual((result["announced"], result["reused"]), (7, 7))
        self.assertLess(max(result["dispatch"]), MS)
        self.assertGreater(result["arrival"][-1], 1400*MS)

    def test_both_orders(self):
        with redirect_stdout(StringIO()):
            failed = replay()
        self.assertEqual(len(failed), 8)
        self.assertIn(("events", INLINE+"_delay", 0), failed)
        self.assertIn(("backwards", INLINE, 0), failed)
        self.assertIn((INLINE, "reverse", "rearm", 15, False), failed)
