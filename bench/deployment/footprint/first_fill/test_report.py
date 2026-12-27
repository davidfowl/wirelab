import unittest

from .report import HERE, check, read


class FirstFill(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = read(HERE / "trials.jsonl")

    def test_complete(self):
        self.assertEqual(len(check(self.pins, self.rows, False)), 36)
        self.assertEqual(len(check(*read(HERE / "probe.jsonl"), True)), 8)

    def test_drop_worst(self):
        self.rows.remove(max(self.rows, key=lambda r: r["cpu_ns"]))
        with self.assertRaises(ValueError):
            check(self.pins, self.rows, False)

    def test_same_build(self):
        self.pins["inline/Store"] = self.pins["stock/Store"]
        with self.assertRaisesRegex(ValueError, "artifact list"):
            check(self.pins, self.rows, False)

    def test_relabelled_stock(self):
        self.rows[2] = dict(self.rows[0], server="repeat")
        with self.assertRaisesRegex(ValueError, "duplicate wave sequence"):
            check(self.pins, self.rows, False)

    def test_wrong_repeat(self):
        self.rows[2]["binary"] = self.pins["inline/Store"]
        with self.assertRaisesRegex(ValueError, "host"):
            check(self.pins, self.rows, False)

    def test_early_close(self):
        self.rows[1]["end_peers"] -= 1
        with self.assertRaisesRegex(ValueError, "workload"):
            check(self.pins, self.rows, False)

    def test_omitted_wave(self):
        self.rows[0]["wave_ns"].pop()
        with self.assertRaisesRegex(ValueError, "missing wave"):
            check(self.pins, self.rows, False)

    def test_mixed_timing(self):
        self.rows[0]["first"] = {}
        with self.assertRaisesRegex(ValueError, "instrumented timing"):
            check(self.pins, self.rows, False)

    def test_wrong_gc(self):
        pins, rows = read(HERE / "probe.jsonl")
        rows[1]["config"]["GCConserveMem"] = "9"
        with self.assertRaisesRegex(ValueError, "GC configuration"):
            check(pins, rows, True)

    def test_counter_reset(self):
        pins, rows = read(HERE / "probe.jsonl")
        rows[1]["last"]["allocated"] = 0
        with self.assertRaisesRegex(ValueError, "GC counters"):
            check(pins, rows, True)
