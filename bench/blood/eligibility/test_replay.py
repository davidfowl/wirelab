"""Reject lost reuse, substituted binaries, invented completions and broken clocks."""
import unittest

from .replay import CURRENT, HERE, MS, PINS, check, read, recent, run, trace


def row_at(file, index):
    return list(read(HERE/(file+".jsonl")))[index]


class TestReplay(unittest.TestCase):
    def test_one_second_is_late(self):
        row = row_at("recent", 0)
        row["stamps"][0][2] = row["stamps"][0][0]+run.WINDOW
        self.assertEqual(check(row, next(recent()), PINS), ["late admission"])

    def test_build_changed(self):
        with self.assertRaisesRegex(ValueError, "wrong trial"):
            check(row_at("current/recent", 0), next(recent()), PINS)

    def test_early_send_is_required(self):
        row = row_at("recent", 22)
        self.assertEqual(check(row, list(recent())[22], PINS), ["late setup"])

    def test_extra_displacement_even_with_prompt_reply(self):
        row = row_at("current/repeat", 22)
        self.assertEqual(row["closed"], [0, 1])
        self.assertEqual(row["reused"], 7)
        self.assertEqual(check(row, list(recent())[22], CURRENT), ["wrong displacement or missing successor"])

    def test_abort_cannot_gain_a_fifth_completion(self):
        row = row_at("current/repeat", 14)
        point = list(recent())[14]
        self.assertEqual(check(row, point, CURRENT), ["ValueError('unexpected announced close')"])
        row["stamps"][4][2] = row["stamps"][3][2]+MS
        with self.assertRaisesRegex(ValueError, "verified prefix"):
            check(row, point, CURRENT)

    def test_timer_and_poll(self):
        for change in ("absent", "twice", "late", "unused"):
            row = row_at("trace", 0)
            events = row["events"]
            d = next(e for e in events if e[0] == "D")
            if change == "absent":
                events[:] = [e for e in events if e[0] != "D"]
            elif change == "twice":
                events.insert(events.index(d), d)
            elif change == "late":
                events.remove(d)
                events.append(d)
            else:
                d[-1] -= 1
            with self.assertRaises(ValueError, msg=change):
                trace(row, [], [], [])

    def test_initial_worker_must_precede_completed_warmup(self):
        row = row_at("trace", 0)
        [e for e in row["events"] if e[0] == "W"][1][-1] = row["start"]
        with self.assertRaisesRegex(ValueError, "late warm worker"):
            trace(row, [], [], [])

    def test_return_requires_owner_send_before_accept(self):
        row = row_at("trace", 2)
        replacement = [e for e in row["events"] if e[0] == "A"][-1]
        replacement[-1] = row["attempt"]-1
        with self.assertRaisesRegex(ValueError, "early replacement"):
            trace(row, [], [], [])

    def test_packet_time_is_not_reply_time(self):
        row = row_at("receipt", 2)
        self.assertTrue(all(k[3]-a < run.WINDOW for k, (a, _, _) in zip(row["samples"], row["stamps"])))
        self.assertEqual(check(row, (2, 70, 8, False, "age_trace"), PINS), ["late admission"])
        row["samples"][5][2:4] = row["samples"][4][2:4]
        with self.assertRaisesRegex(ValueError, "receipt order"):
            trace(row, [], [], [], 550)

    def test_wrong_client(self):
        row = row_at("receipt", 0)
        [e for e in row["events"] if e[0] == "A"][-1][3] = 14
        with self.assertRaisesRegex(ValueError, "wrong client"):
            trace(row, [], [], [], 0)
