"""Retain both orders, the ordinary losses and the independent clock failure."""
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase
from unittest.mock import patch

from .replay import HERE, LEAD, MS, PINS, previous, record_check, replay, rows, trial


def sample(arm=LEAD+"_start", phase=0, mode="events"):
    return next(r for r in rows(HERE/(mode+".jsonl")) if (r["arm"], r["delay"]) == (arm, phase))


def check(row):
    return trial(row, row["arm"], row["delay"])


class Lead(TestCase):
    def test_both_orders(self):
        for mode in ("events", "backwards"):
            for phase in (0, 15):
                old = check(sample("fence_start", phase, mode))
                new = check(sample(LEAD+"_start", phase, mode))
                self.assertLess(old["handoff"][0], 0)
                self.assertEqual(old["handoff"][2], 6)
                self.assertGreater(new["handoff"][0], 100*MS)
                self.assertGreaterEqual(new["handoff"][1], 2)
                self.assertEqual(new["handoff"][2], 7)
                self.assertFalse(old["passed"])
                self.assertTrue(new["passed"])
                self.assertFalse(check(sample("fence_pause", phase, mode))["passed"])
                self.assertTrue(check(sample(LEAD+"_pause", phase, mode))["passed"])

    def test_no_pause_no_guarantee(self):
        result = check(sample(LEAD, 15))
        self.assertEqual((result["announced"], result["reused"]), (6, 7))
        self.assertGreater(max(result["arrival"]), 1483*MS)
        self.assertLess(max(result["dispatch"]), 40*MS)
        self.assertNotIn("handoff", result)

    def test_marker_generation(self):
        row = sample()
        next(e for e in row["events"] if e[0] == "L")[2] += 1
        with self.assertRaisesRegex(ValueError, "first marker"):
            check(row)

    def test_marker_expiry(self):
        row = sample()
        next(e for e in row["events"] if e[0] == "L")[4] += 1
        with self.assertRaisesRegex(ValueError, "first marker"):
            check(row)

    def test_marker_not_handed_off(self):
        row = sample()
        next(e for e in row["events"] if e[0] == "G")[3] = 0
        with self.assertRaisesRegex(ValueError, "publication handoff"):
            check(row)

    def test_clock_before_drain(self):
        row = sample()
        next(e for e in row["events"] if e[0] == "G")[1] = 1
        with self.assertRaisesRegex(ValueError, "grant sample"):
            check(row)

    def test_reversed_join_order(self):
        row = sample()
        first, second = [e for e in row["events"] if e[0] == "J"][:2]
        first[-1] = second[-1] + 1
        with self.assertRaisesRegex(ValueError, "join order"):
            check(row)

    def test_short_stall(self):
        row = sample()
        pause = next(e for e in row["events"] if e[0] == "S")
        pause[4] = pause[3]+35*MS-1
        with self.assertRaisesRegex(ValueError, "worker hold"):
            check(row)

    def test_stall_removed(self):
        row = sample()
        row["events"] = [e for e in row["events"] if e[0] != "S"]
        with self.assertRaisesRegex(ValueError, "intervention"):
            check(row)

    def test_fifo_is_not_send_order(self):
        row = sample(LEAD+"_trace", 15, "backwards")
        self.assertTrue(check(row)["passed"])
        self.assertLess(row["returns"][5][2], row["returns"][4][2])
        ids = {(e[1], e[2]): e[3] for e in row["events"] if e[0] == "A"}
        order = [ids[e[1], e[2]] for e in row["events"] if e[0] == "J"]
        self.assertLess(order.index(4), order.index(5))

    def test_clock_failure_is_distinct(self):
        row = list(rows(HERE/"back.jsonl"))[5]
        point = LEAD, 70, 3
        with patch.dict(previous.queue.PINS, PINS):
            self.assertTrue(previous.qualify.passed(row))
            with self.assertRaisesRegex(ValueError, "delivery"):
                previous.queue.check(row, point)
            self.assertIn("delivery", record_check(previous.queue.check, row, point))
            row["stamps"][-1][3] += 1
            with self.assertRaisesRegex(ValueError, "changed receipt"):
                record_check(previous.queue.check, row, point)

    def test_existing_failure_cannot_mask_another(self):
        with patch.dict(previous.queue.PINS, PINS):
            for field, index in (("stamps", 3), ("returns", 0)):
                row = list(rows(HERE/"back.jsonl"))[5]
                row[field][0][index] = 0
                with self.assertRaisesRegex(ValueError, "different failed row"):
                    record_check(previous.queue.check, row, (LEAD, 70, 3))

    def test_preserved_misses(self):
        with redirect_stdout(StringIO()):
            misses = replay(repeat=False)
        self.assertEqual(len(misses), 19)
        self.assertIn((LEAD, "reverse", LEAD, 0, False), misses)
        self.assertIn((LEAD, "matrix", (LEAD, 20, 2), {"late": list(range(3, 9))}), misses)

    def test_isolated_repeat(self):
        with redirect_stdout(StringIO()):
            misses = replay()
        self.assertEqual(len(misses), 24)
        for phase in (0, 15):
            result = check(sample(LEAD, phase, "repeat/ordinary"))
            self.assertLess(max(result["dispatch"]), 2*MS)
            self.assertEqual((result["announced"], result["reused"]), (7, 7))
            self.assertIn(("repeat/ordinary", LEAD, phase), misses)
        self.assertIn((LEAD, "repeat/reverse", LEAD, 15, False), misses)
