import json
import unittest

from .replay import HERE, check, check_eof, guards


class Full(unittest.TestCase):
    def setUp(self):
        self.rows = [json.loads(s) for s in (HERE/"first.jsonl").read_text().splitlines()]

    def test_both_orders(self):
        check(self.rows)
        check([json.loads(s) for s in (HERE/"reverse.jsonl").read_text().splitlines()], True)
        with self.assertRaisesRegex(ValueError, "schedule"):
            check(self.rows[:-1])

    def test_prior_also_serves_both_replies(self):
        self.rows[-1]["cuts"] = self.rows[5]["cuts"]
        with self.assertRaisesRegex(ValueError, "handoff"):
            check(self.rows)

    def test_do_not_hide_second_receive(self):
        after = self.rows[-1]["cuts"][2]
        after[5], after[12] = 1, 2
        with self.assertRaisesRegex(ValueError, "receives"):
            check(self.rows)

    def test_wait_charge_and_resume_copy(self):
        for stage, field, message in ((1, 18, "waiting"), (2, 9, "handoff"),
                                      (2, 0, "cursor"), (2, 14, "resumed")):
            event = self.rows[-1]["cuts"][stage]
            event[field] += 1
            with self.assertRaisesRegex(ValueError, message):
                check(self.rows)
            event[field] -= 1

    def test_probe_below_threshold(self):
        self.rows[6]["cuts"][1][13] = 1
        with self.assertRaisesRegex(ValueError, "waiting"):
            check(self.rows)

    def test_truncated_head(self):
        rows = [json.loads(s) for s in (HERE/"eof.jsonl").read_text().splitlines()]
        check_eof(rows, self.rows)
        rows[-1]["reply"] += "x"
        with self.assertRaisesRegex(ValueError, "EOF response"):
            check_eof(rows, self.rows)

    def test_one_second_is_a_miss(self):
        lines = (HERE/"guards.log").read_text().splitlines()
        guards(lines)
        lines[3] = "trickle 32 clients, a prompt one waited at most 1000 ms"
        with self.assertRaisesRegex(ValueError, "prompt"):
            guards(lines)
