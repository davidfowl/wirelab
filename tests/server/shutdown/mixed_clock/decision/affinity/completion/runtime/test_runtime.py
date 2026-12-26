"""Preserve the mismatches and exercise the worker clock boundary."""
import json
import unittest

from .replay import HERE, check, classify, clocks, replay


def load(name):
    return list(map(json.loads, (HERE / name).read_text().splitlines()))


class Clocks(unittest.TestCase):
    def setUp(self):
        self.controls = load("controls.jsonl")
        self.row = self.controls[0]
        self.trace = self.row["runtime"]["2"]

    def test_controls(self):
        rows = replay(self.controls, controls=True)
        self.assertEqual(sum("error" in r["verdict"] for r in self.controls), 4)
        self.assertIsNone(rows[2]["2"][0]["cpu"])
        sleep, spin = (r["2"][1] for r in rows[-2:])
        self.assertLess(sleep["cpu"][1], 20_000_000)
        self.assertGreaterEqual(spin["cpu"][0], 20_000_000)
        self.assertGreaterEqual(sleep["wall"], 20_000_000)

    def test_wrong_thread(self):
        self.trace["after"]["worker"] += 1
        with self.assertRaisesRegex(ValueError, "changed inside reset"):
            check(self.row, [])

    def test_continuation_can_move(self):
        self.trace["check"]["worker"] += 1
        # Even a plausible positive delta must not be reported.
        gap, reset = check(self.row, [])["2"]
        self.assertIsNone(gap["cpu"])
        self.assertIsNotNone(reset["cpu"])

    def test_shared_bracket_cannot_pay_twice(self):
        a, b, c = (self.row["runtime"]["3"][k] for k in ("check", "before", "after"))
        b["cpu"] = a["cpu"] + b["end"] - a["begin"]
        c["cpu"] = b["cpu"] + c["end"] - b["begin"]
        with self.assertRaisesRegex(ValueError, "impossible thread CPU"):
            check(self.row, [])

    def test_skipped_token(self):
        self.trace["check"]["worker"] = 100000
        with self.assertRaisesRegex(ValueError, "missing thread token"):
            check(self.row, [])

    def test_clock_labels_alone_do_not_prove_delay(self):
        sleep, spin = self.controls[-2:]
        spin["delay"], sleep["delay"] = "sleep", "cpu"
        with self.assertRaisesRegex(ValueError, "delay controls"):
            clocks([spin, sleep], controls=True)

    def test_marker_outside_bracket(self):
        self.trace["before"]["end"] = self.row["completion"]["2"]["resetStart"] + 1
        with self.assertRaisesRegex(ValueError, "unordered"):
            check(self.row, [])

    def test_missing_path(self):
        failed = self.controls[1]
        failed["runtime"]["2"]["before"] = self.trace["before"]
        with self.assertRaisesRegex(ValueError, "skipped path"):
            check(failed, [])

    def test_impossible_cpu(self):
        self.trace["after"]["cpu"] += 1_000_000_000
        with self.assertRaisesRegex(ValueError, "impossible CPU"):
            check(self.row, [])

    def test_wait_reversed(self):
        self.trace["before"]["wait"] = self.trace["after"]["wait"] + 1
        with self.assertRaisesRegex(ValueError, "counter reversed"):
            check(self.row, [])

    def test_charge_can_lag(self):
        # A real charge exceeds the interval. It cannot substitute for
        # the synchronously sampled thread CPU clock.
        gap = check(self.row, [])["3"][0]
        self.assertGreater(gap["charged"], gap["wall"])

    def test_one_tick_can_escape(self):
        gap = check(self.row, [])["2"][0]
        self.trace["check"]["cpu"] += 1
        self.assertEqual(check(self.row, [])["2"][0]["cpu"][0], gap["cpu"][0] - 1)

    def test_missing_overlap(self):
        rows = load("missed.jsonl")
        with self.assertRaisesRegex(ValueError, "no compiler progress around read"):
            replay(rows)
        self.assertEqual([classify(r) for r in rows[:-1]], ["passed"] * 8)
        self.assertEqual(len(clocks(rows[:-1])), 8)
        read = rows[4]["portable"]["3"]
        self.assertEqual((read["before"]["rattle"], read["after"]["rattle"]), (448, 448))

    def test_review(self):
        data = load("review.jsonl")
        results = replay(data)
        self.assertEqual([classify(r) for r in data[:-1]], ["passed"] * 8)
        self.assertEqual(sum(parts[1]["cpu"][0] == 0 for row in results
                             for parts in row.values()), 4)

    def test_real_order_failure(self):
        data = load("repeat.jsonl")
        results = replay(data)
        self.assertEqual([classify(r) for r in data[:-1]], ["passed", "order 3"] + ["passed"] * 6)
        row = data[1]
        self.assertEqual(row["phase"], "before")
        self.assertEqual(row["lines"][2][0], "interrupted 1")
        self.assertEqual([row["reads"][k]["bytes"] for k in ("2", "3")], [16 << 20] * 2)
        self.assertEqual((row["decision"]["passed"], row["third"]["cancelledAtCheck"]), (1, 1))
        self.assertLess(row["clock"]["callback"], row["third"]["checking"])
        self.assertEqual(set(results[1]), {"2"})
        lo, hi = results[1]["2"][1]["cpu"]
        self.assertEqual((lo, hi), (254445569, 358617280))

    def test_wide_delay_bracket(self):
        rows = load("wide.jsonl")
        with self.assertRaisesRegex(ValueError, "delay controls did not separate CPU"):
            replay(rows, controls=True)
        low, high = clocks(rows)[-2]["2"][1]["cpu"]
        self.assertLess(low, 20_000_000)
        self.assertGreater(high, 20_000_000)

    def test_nested_cpu_reads(self):
        rows = load("narrow.jsonl")
        results = replay(rows, controls=True)
        self.assertLess(results[-2]["2"][1]["cpu"][1], 20_000_000)
        self.assertGreaterEqual(results[-1]["2"][1]["cpu"][0], 20_000_000)
        after = rows[0]["runtime"]["2"]["after"]
        after["cpuBegin"] = after["begin"] - 1
        with self.assertRaisesRegex(ValueError, "unordered"):
            check(rows[0], [])


class CpuOnly(unittest.TestCase):
    def setUp(self):
        self.records = load("narrow.jsonl")
        for row in self.records:
            row["worker_clock"] = "cpu"
            for writer in row["runtime"].values():
                for sample in writer.values():
                    for key in ("wait", "charged", "slices"):
                        del sample[key]

    def test_absent_is_unknown(self):
        results = replay(self.records, controls=True)
        reset = results[0]["2"][1]
        self.assertIsNone(reset["wait"])
        self.assertIsNone(reset["charged"])
        self.assertIsNotNone(reset["cpu"])

    def test_no_fabricated_zeroes(self):
        self.records[0]["runtime"]["2"]["check"]["wait"] = 0
        with self.assertRaisesRegex(ValueError, "clock fields"):
            check(self.records[0], [])

    def test_strict_mode(self):
        self.records[0] = load("narrow.jsonl")[0]
        with self.assertRaisesRegex(ValueError, "mixed clock modes"):
            clocks(self.records, controls=True)
        with self.assertRaisesRegex(ValueError, "mixed clock modes"):
            replay(self.records, controls=True)

    def test_missing_scheduler_does_not_relax_cpu(self):
        self.records[0]["runtime"]["2"]["after"]["cpu"] += 1_000_000_000
        with self.assertRaisesRegex(ValueError, "impossible CPU"):
            check(self.records[0], [])

    def test_tagged_scheduler_requires_narrow_brackets(self):
        old = load("controls.jsonl")[0]
        old["worker_clock"] = "both"
        with self.assertRaisesRegex(ValueError, "missing narrow CPU bracket"):
            check(old, [])
