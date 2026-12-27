import unittest

from .report import HERE, check, decision, read, verify


class Comparison(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = read(HERE / "trials.jsonl")

    def test_complete(self):
        self.assertEqual(len(check(self.pins, self.rows, False)), 60)
        self.assertEqual(len(check(*read(HERE / "probe.jsonl"), True)), 8)

    def test_missing_worst_round(self):
        self.rows.remove(max(self.rows, key=lambda r: r["cpu_ns"]))
        with self.assertRaises(ValueError):
            check(self.pins, self.rows, False)

    def test_wrong_host(self):
        self.rows[1]["binary"] = self.pins["Probe"]
        with self.assertRaisesRegex(ValueError, "host"):
            check(self.pins, self.rows, False)

    def test_worker_missing(self):
        next(r for r in self.rows if r["server"] == "nginx")["processes"] = 4
        with self.assertRaisesRegex(ValueError, "host"):
            check(self.pins, self.rows, False)

    def test_one_peer_left(self):
        self.rows[0]["end_peers"] -= 1
        with self.assertRaisesRegex(ValueError, "workload"):
            check(self.pins, self.rows, False)

    def test_too_many_concurrent_waiters(self):
        self.rows[0]["peak_waiters"][5] = 5
        with self.assertRaisesRegex(ValueError, "workload"):
            check(self.pins, self.rows, False)

    def test_client_clock(self):
        self.rows[0]["dispatch_us"][1] = self.rows[0]["release_us"][2] + 1
        with self.assertRaises(ValueError):
            check(self.pins, self.rows, False)

    def test_wrong_configuration(self):
        pins, rows = read(HERE / "probe.jsonl")
        rows[1]["config"]["GCConserveMem"] = "0"
        with self.assertRaisesRegex(ValueError, "collector setting"):
            check(pins, rows, True)

    def test_ignoring_anonymous_memory(self):
        self.rows[0]["end"]["Pss"] = self.rows[0]["end"]["Pss_File"]
        with self.assertRaisesRegex(ValueError, "memory counters"):
            check(self.pins, self.rows, False)

    def test_decisions(self):
        tied = [[10, 10, 10, 10, 9, 10]] * 5 + [[10, 10, 10, 10, 9, 9]]
        pooled = [[10, 5, 10, 10, 9, 10]] * 3 + [[1, 2, 1, 10, 9, 10]] * 3
        self.assertEqual(decision(tied), (True, False))
        self.assertEqual(decision(pooled), (False, True))
        verify([tied, pooled])
