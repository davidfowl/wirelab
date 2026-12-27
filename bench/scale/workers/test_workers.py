"""The current pool must attempt every size. Keep old skips replayable in isolation."""
import json
import unittest

from bench.scale.active import report as active
from bench.scale.active.run import WAVES, quantiles
from bench.scale.active.test_active import trial as active_trial
from bench.scale.idle import report as idle
from bench.scale.idle.test_report import trial as idle_trial
from bench.scale.run import command, listener
from .report import HERE, read


class Workers(unittest.TestCase):
    def test_limits_match_command(self):
        for clients, slots in ((100, 512), (1000, 1024), (10000, 10024)):
            self.assertEqual(command("Blood", ["store", "1"], None, clients), ["store", "1", "8", str(slots)])
            self.assertEqual(listener("Blood", clients), dict(pool=dict(workers=8, connections=slots)))
            row = dict(idle_trial(clients), server="Blood", **listener("Blood", clients))
            idle.check(row)
            with self.assertRaisesRegex(ValueError, "wrong worker pool"):
                idle.check(dict(row, pool=dict(workers=8, connections=slots - 1)))

    def test_no_skipping_live_attempt(self):
        row = dict(server="Blood", clients=1000, round=1, status="worker limit")
        for check in (active.check, idle.check):
            check(row)
            with self.assertRaisesRegex(ValueError, "worker limit"):
                check(dict(row, **listener("Blood", 1000)))
        failure = dict(row, status="wave failed", **listener("Blood", 1000))
        active.check(failure)
        with self.assertRaisesRegex(ValueError, "incomplete trial"):
            active.check(dict(failure, cpu_ns=100))
        mixed = [json.dumps(row), json.dumps(dict(failure, round=2))]
        with self.assertRaisesRegex(ValueError, "mixed Blood"):
            active.read(mixed, 2, ["Blood"], [1000])
        mixed[1] = json.dumps(dict(idle_trial(1000), server="Blood", round=2, **listener("Blood", 1000)))
        with self.assertRaisesRegex(ValueError, "mixed Blood"):
            idle.read(mixed, 2, [1000], ["Blood"])

    def test_components(self):
        # These altered times still fit the wave and exceed each component.
        row = dict(active_trial(), server="Blood", clients=1000, checked=WAVES * 1000,
                   **listener("Blood", 1000))
        active.check(row)
        with self.assertRaisesRegex(ValueError, "component bound"):
            active.check(dict(row, release_us=[.5, .92, 1.]))
        idle_row = idle_trial(1000)
        for item in ("first", "burst"):
            idle_row[item]["release_us"] = [.4, .92, 1.]
        with self.assertRaisesRegex(ValueError, "component bound"):
            idle.check(idle_row)

    def test_disjoint_slow_clients_and_rounding(self):
        # Different clients have the longest dispatch and exchange.
        d, e = [1000] + [0] * 99, [0] * 99 + [1000]
        row = dict(dispatch_us=quantiles(d), exchange_us=quantiles(e),
                   release_us=quantiles(a+b for a, b in zip(d, e)))
        self.assertGreater(row["release_us"][1], row["dispatch_us"][1] + row["exchange_us"][1])
        active.latency_bound(row)
        # Both four-nanosecond parts round down. Their sum rounds up.
        active.latency_bound(dict(dispatch_us=[0]*3, exchange_us=[0]*3, release_us=[.01]*3))

    def test_saved_matrix(self):
        busy, quiet = read(HERE)
        self.assertEqual((len(busy), len(quiet)), (25, 50))
        self.assertTrue(all(row["status"] == "ok" for table in (busy, quiet) for row in table.values()))
