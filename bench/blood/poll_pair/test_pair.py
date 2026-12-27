"""Check what the watch observes independently of the client verdict."""
from contextlib import redirect_stdout
from io import StringIO
from unittest import TestCase

from .replay import CANDIDATE, HERE, MS, key, replay, rows, schedule, trial


def sample(mode="events", arm=CANDIDATE+"_trace", phase=0):
    return next(r for r in rows(HERE/(mode+".jsonl")) if (r["arm"], r["delay"]) == (arm, phase))


def check(row):
    return trial(row, (row["arm"], row["delay"], True))


def tags(row, tag):
    return [e for e in row["events"] if e[0] == tag]


class Pair(TestCase):
    def test_observed(self):
        for mode in ("events", "backwards"):
            for row, case in zip(rows(HERE/(mode+".jsonl")), schedule(mode == "backwards"), strict=True):
                result = trial(row, case)
                if "timing" not in result:
                    continue
                ids, limit, paired, gap, joined, _ = result["timing"]
                if not paired:
                    self.assertEqual((mode, *case), ("events", "fence_pop_all_trace", 0, True))
                    self.assertEqual(ids, [4, 3, 2, 0, 1])
                    self.assertFalse(result["passed"])
                    continue
                self.assertEqual(ids, [1, 0])
                self.assertIn(limit, (1, 2))
                if case[0].startswith(CANDIDATE):
                    self.assertEqual(joined, 7)
                    self.assertGreater(gap, 100*MS)
                else:
                    self.assertFalse(result["passed"])
                    self.assertEqual(joined, 6)
                    self.assertLess(abs(gap), MS)

    def test_cutoff(self):
        for mode, escapes in (("events", 2), ("backwards", 1)):
            result = check(sample(mode, CANDIDATE+"_all_trace"))
            _, _, escaped, retired = result["timing"][-1]
            self.assertEqual(len(escaped), escapes)
            self.assertEqual(retired, [1])
            self.assertEqual((result["announced"], result["reused"]), (7, 7))
            self.assertGreater(result["arrival"][-1], 1300*MS)
            self.assertLess(max(result["dispatch"]), 2*MS)

    def test_first_byte_does_not_prove_completion(self):
        row = sample(arm=CANDIDATE+"_one_trace")
        result = check(row)
        self.assertLess(row["stamps"][-1][1]-row["requests"][-1][0], 1000*MS)
        self.assertGreater(result["arrival"][-1], 1056*MS)
        self.assertFalse(result["passed"])

    def test_pause_is_not_a_batch_witness(self):
        row = sample()
        tags(row, "B")[1][3] += 1
        result = check(row)
        self.assertTrue(result["passed"])
        self.assertFalse(result["timing"][2])

    def test_poll_before_resume(self):
        row = sample()
        row["pause"][2:] = [200*MS, 201*MS]
        with self.assertRaisesRegex(ValueError, "poll before resume"):
            check(row)

    def test_wrong_generation(self):
        row = sample()
        tags(row, "B")[0][2] += 1
        with self.assertRaisesRegex(ValueError, "batch owner"):
            check(row)

    def test_later_report_cannot_replace_owner(self):
        row = sample()
        first, *rest = tags(row, "B")
        self.assertTrue(any(e[1] == first[1] and key(e) != key(first) for e in rest))
        row["events"].remove(first)
        with self.assertRaisesRegex(ValueError, "batch coverage"):
            check(row)

    def test_wrong_capacity(self):
        row = sample(arm=CANDIDATE+"_one_trace")
        tags(row, "B")[0][6] = 2
        with self.assertRaisesRegex(ValueError, "one job"):
            check(row)

    def test_wrong_iteration(self):
        row = sample()
        tags(row, "B")[1][4] = 0
        with self.assertRaisesRegex(ValueError, "batch order"):
            check(row)

    def test_marker_extension(self):
        row = sample()
        tags(row, "L")[0][-1] += 1
        with self.assertRaisesRegex(ValueError, "marker interval"):
            check(row)

    def test_marker_after_follower(self):
        row = sample()
        mark = tags(row, "L")[0]
        row["events"].remove(mark)
        row["events"].insert(row["events"].index(tags(row, "B")[1])+1, mark)
        with self.assertRaisesRegex(ValueError, "first collection"):
            check(row)

    def test_grant_sample(self):
        row = sample()
        tags(row, "G")[0][1] += 1
        with self.assertRaisesRegex(ValueError, "grant sample"):
            check(row)

    def test_retained_outcomes(self):
        with redirect_stdout(StringIO()):
            failed = replay()
        self.assertEqual(len(failed), 35)
        self.assertIn(("events", "fence_pop_all_trace", 0, True, "pair not witnessed"), failed)
        self.assertIn(("events", CANDIDATE, 15, False), failed)
        self.assertIn((CANDIDATE, "reverse", CANDIDATE, 0, False), failed)
        self.assertIn(("repeat", "fence_lead", 0, True), failed)
        self.assertNotIn(("repeat", CANDIDATE, 15, False), failed)

    def test_old_quick_pop(self):
        for action in ("omit", "swap", "clock", "identity"):
            row = sample("backwards", "fence_pop_all_trace")
            first, second = tags(row, "L")
            if action == "omit":
                row["events"].remove(first)
            elif action == "swap":
                first[:], second[:] = second[:], first[:]
            elif action == "clock":
                tags(row, "G")[0][1] = 1
            else:
                tags(row, "G")[0][2:4] = [99, 0]
            with self.assertRaisesRegex(ValueError, "control marker order|grant sample|leader publication"):
                check(row)

    def test_old_watch_one_marker(self):
        row = sample(arm="fence_pop_trace")
        tags(row, "L")[0][1:3] = tags(row, "B")[1][1:3]
        with self.assertRaisesRegex(ValueError, "control marker order"):
            check(row)

    def test_delayed_events(self):
        for tag, error in (("D", "grant order"), ("J", "join report")):
            row = sample()
            record = tags(row, tag)[0]
            row["events"].remove(record)
            if tag == "J":
                row["events"].insert(row["events"].index(tags(row, "B")[2])+1, record)
            else:
                row["events"].append(record)
            with self.assertRaisesRegex(ValueError, error):
                check(row)

    def test_turn_boundary(self):
        row = sample()
        tags(row, "J")[0][-1] = tags(row, "B")[2][3]+1
        with self.assertRaisesRegex(ValueError, "join after turn"):
            check(row)
        row = sample()
        tags(row, "B")[2][6] = 0
        with self.assertRaisesRegex(ValueError, "join report"):
            check(row)

    def test_time_between_drains(self):
        forward = sample(arm=CANDIDATE+"_all_trace")
        dispatch = next(e for e in tags(forward, "P") if e[1] == 5)
        visit = next(e for e in tags(forward, "V") if key(e) == key(dispatch) and e[3] == 2)
        close = next(e for e in tags(forward, "C") if key(e) == key(dispatch))
        self.assertGreater(visit[-1]-dispatch[-1], 33*MS)
        self.assertGreater(close[3]-100*MS-visit[-1], 96*MS)
        self.assertGreater(close[3], dispatch[5])
        reverse = sample("backwards", CANDIDATE+"_all_trace")
        drain = next(e for e in tags(reverse, "D") if e[1] == 3)
        self.assertGreater(drain[-1]-drain[3], 35*MS)
        last = tags(reverse, "P")[-1]
        prior_due = next(e[3] for e in tags(reverse, "D") if e[1] == 6)
        self.assertLess(last[-1], prior_due)
