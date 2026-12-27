"""Check overt and subtle changes to ordering, identities, timing and reuse."""
import unittest

from .replay import HERE, MS, PINS, check, problems, qualification, read, run, trace


def row(name, index):
    return list(read(HERE/(name+".jsonl")))[index]


def event(trial, tag, index=0):
    return [e for e in trial["events"] if e[0] == tag][index]


class Clocks(unittest.TestCase):
    def test_two_on_time_responses_can_cost_two_seats(self):
        r = row("trace", 0)
        self.assertTrue(trace(r))
        self.assertEqual(problems(r), ["displacement or reuse"])
        r["closed"] = [0]
        r["reused"] = 8
        with self.assertRaisesRegex(ValueError, "unmatched double"):
            check(r, (8, True, "stock_trace"))

    def test_wrong_program(self):
        r = row("trace", 1)
        r["sha256"] = PINS["stock_trace"]
        with self.assertRaisesRegex(ValueError, "program"):
            check(r, (8, True, "safe_trace"))

    def test_late_startup_worker(self):
        r = row("trace", 1)
        event(r, "W")[-1] = r["end"]
        with self.assertRaisesRegex(ValueError, "startup"):
            trace(r)

    def test_generation_and_client(self):
        for tag, index in (("A", 3), ("R", 2)):
            r = row("trace", 1)
            event(r, tag, -1)[index] += 1
            with self.assertRaisesRegex(ValueError, "wrong"):
                trace(r)

    def test_resume_before_refill(self):
        r = row("trace", 1)
        event(r, "C")[2] = event(r, "A", -1)[2]-1
        with self.assertRaisesRegex(ValueError, "after refill"):
            trace(r)

    def test_confirm_after_worker_resumes(self):
        r = row("trace", 3)
        commit = event(r, "C")
        commit[2] = event(r, "T")[2]-1
        with self.assertRaisesRegex(ValueError, "watch pause"):
            trace(r)

    def test_false_claim(self):
        r = row("trace", 1)
        event(r, "C")[-1] = 1
        with self.assertRaisesRegex(ValueError, "wire"):
            trace(r)

    def test_missing_confirmation_grace(self):
        r = row("trace", 3)
        event(r, "N")[1] = event(r, "T")[1]-50*MS+1
        with self.assertRaisesRegex(ValueError, "confirmation"):
            trace(r)

    def test_replacement_cleanup_cannot_replace_primary_departure(self):
        r = row("refill-trace-reverse", 1)
        self.assertFalse(trace(r))
        r["events"].remove(event(r, "L"))
        with self.assertRaisesRegex(ValueError, "vacancy"):
            trace(r)

    def test_extra_cleanup(self):
        r = row("trace-reverse", 0)
        r["events"].append(["L", r["end"]+500*MS])
        with self.assertRaisesRegex(ValueError, "departure"):
            trace(r)

    def test_exactly_one_second_is_late(self):
        r = row("refill-plain", 0)
        r["end"] = r["start"] + run.WINDOW
        self.assertEqual(problems(r), ["late waiter"])

    def test_preserve_both_failures(self):
        r = row("safe-first", 5)
        self.assertCountEqual(qualification(r, (0, 512, 65, "whole", "safe")),
                              ["admission deadline", "excess retirements"])
