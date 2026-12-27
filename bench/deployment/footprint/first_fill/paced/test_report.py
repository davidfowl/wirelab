import unittest

from . import report


class Replay(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = report.baseline.read(report.HERE / "trials.jsonl")

    def test_matrix(self):
        rows, probes = report.baseline.captures(report.HERE, nginx=True)
        self.assertEqual((len(rows), len(probes)), (48, 8))
        for row in (*rows.values(), *probes.values()):
            self.assertGreaterEqual(report.check(row), 0)

    def test_wrong_reference(self):
        ref = next(row for row in self.rows if row["server"] == "nginx")
        ref["processes"] -= 1
        with self.assertRaisesRegex(ValueError, "host"):
            report.baseline.check(self.pins, self.rows, False, nginx=True)

    def test_shared_cpu_or_wrong_interval(self):
        for change in (dict(driver_cpus=[0]), dict(server_cpus=[0, 1, 2, 4]), dict(interval_ns=49_999_999)):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "affinity or pace"):
                report.check(self.rows[0] | change)

    def test_unreported_throttle(self):
        del self.rows[0]["cgroup"]["nr_throttled"]
        with self.assertRaisesRegex(ValueError, "CPU counters"):
            report.check(self.rows[0])

    def test_delay_categories(self):
        # 10 ns late, then 4 ns late despite 11 ns of slack in the
        # wave (the gate itself opened 15 ns late).
        period = report.clocks.INTERVAL_NS
        sample = dict(release_lag_ns=[0, 15], wave_ns=[period+10, period-11])
        self.assertEqual(list(report.timeline(sample))[1][1], (10, 5, True))
        self.assertEqual(report.delays([sample, sample]), (4, 2, 2, 66.67))
