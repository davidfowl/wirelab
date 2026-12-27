import unittest

from .report import check, common, comparison, decisions, read


class Delivery(unittest.TestCase):
    def setUp(self):
        self.turns = read("trials.jsonl")
        self.probes = read("trace.jsonl")

    def reject(self, message):
        with self.assertRaisesRegex(ValueError, message):
            check(self.turns, self.probes)

    def test_original(self):
        check(self.turns, self.probes)
        result = list(comparison(self.turns))
        self.assertEqual([a for a, _ in result].count("higher"), 4)
        self.assertEqual([b for _, b in result].count("lower"), 4)
        self.assertEqual(result.count(("higher", "lower")), 3)

    def test_independent_and_updated(self):
        review, data = read("review.jsonl"), read("reader/trials.jsonl")
        check(None, review)
        check(data, read("reader/trace.jsonl"))
        common([review, self.turns, data])
        for row in data:
            row["hashes"]["client"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "inputs changed"):
            common([review, self.turns, data])

    def test_noise(self):
        self.assertEqual(decisions(101, 110, 110), "unclear")
        self.assertEqual(decisions(90, 100, 110), "unclear")
        self.assertEqual(decisions(90, 100, 109), "lower")
        self.assertEqual(decisions(101, 90, 90), "higher")

    def test_incomplete(self):
        self.turns.pop()
        self.reject("shorter")

    def test_label_swap(self):
        self.turns[1]["label"] = "off"
        self.reject("trial order")

    def test_unchanged_config(self):
        self.probes[1]["config"] = self.probes[0]["config"]
        self.reject("configuration")

    def test_sendfile_was_used(self):
        self.probes[0]["calls"]["sendfile"] = [200, 1]
        self.reject("delivery path")

    def test_mixed_runs(self):
        self.turns[-1]["hashes"]["nginx"] = "0" * 64
        self.reject("binary changed")

    def test_trace_passed_as_timed(self):
        self.turns[0]["calls"] = self.probes[0]["calls"]
        self.reject("invalid timed")

    def test_broken_cpu_sum(self):
        self.turns[1]["server"]["residual_ns"] += 1
        self.reject("accounting")

    def test_gone_watcher(self):
        self.turns[1]["watch"] = 0
        self.reject("watch threads")

    def test_extra_replacement(self):
        self.turns[1]["dials"] = 204
        self.reject("quota-only")

    def test_plausible_replacement_survives(self):
        self.assertEqual(self.turns[1]["dials"], 200)
        self.turns[1]["dials"] = 201
        check(self.turns, self.probes)
