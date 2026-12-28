from unittest import TestCase

from .report import HERE, check, clients, clocks, load, slow_period


class Progress(TestCase):
    def setUp(self):
        self.data = load(HERE)
        self.samples, self.waves = self.data[1:]

    def test_complete(self):
        trials = check(*self.data)
        self.assertEqual([t["gets"] for t in trials], [720] * 4)
        self.assertEqual(sum(r["served"] for r in self.samples), 5184)
        self.assertEqual(sum(t["wait_longer"] for t in trials), 2875)
        self.assertEqual(sum(t["finished_before_last"] for t in trials), 2859)
        self.assertEqual([t["cold_miss"] for t in trials], [1, 1, 1, 1])
        self.assertEqual([t["growth_miss"] for t in trials], [1, 0, 0, 1])
        self.assertEqual([t["over"] for t in trials], [1, 0, 0, 1])

    def test_lost_client(self):
        del self.waves[1]["wait_7"]
        with self.assertRaisesRegex(ValueError, "client"):
            check(*self.data)

    def test_after_end(self):
        wave = self.waves[0]
        wave["wait_0"] = wave["elapsed_ns"] - wave["grant_ns"] - wave["exchange_0"]
        list(clients(wave))
        wave["wait_0"] += 1
        with self.assertRaisesRegex(ValueError, "outside wave"):
            check(*self.data)

    def test_no_upload_before_grant(self):
        self.waves[2]["first_upload_ns"] = 0
        with self.assertRaisesRegex(ValueError, "upload order"):
            check(*self.data)

    def test_get_percentile(self):
        self.samples[1]["p50_ms"] = 0
        with self.assertRaisesRegex(ValueError, "reported GET latency"):
            clocks(self.samples[1], self.waves[3:6])

    def test_preserve_one_nanosecond(self):
        waves = self.waves[:3]
        for wave in waves:
            for i in range(20):
                wave[f"wait_{i}"] = 0
                wave[f"exchange_{i}"] = 1_000_000
            wave["elapsed_ns"] += 2_000_000_001
        waves[0]["exchange_0"] = 2_000_000_001
        sample = dict(self.samples[0], p50_ms=1, p99_ms=2000, slowest_ms=2000)
        readings = clocks(sample, waves)
        self.assertTrue(slow_period(readings))
        waves[0]["exchange_0"] -= 1
        self.assertFalse(slow_period(clocks(sample, waves)))

    def test_unchanged_latency_can_hide_client_delay(self):
        waves = self.waves[:3]
        before = clocks(self.samples[0], waves)
        # Same reply duration, different writer scheduling. The sample
        # still checks out. Keep the extra wait in the per-client record.
        waves[0]["wait_0"] += 1_000_000
        waves[0]["elapsed_ns"] += 1_000_000
        after = clocks(self.samples[0], waves)
        self.assertEqual(after[0][1], before[0][1])
        self.assertEqual(after[0][2], before[0][2] + 1_000_000)
