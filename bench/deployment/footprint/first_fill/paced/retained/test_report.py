import unittest

from .report import check, read, HERE


class Replay(unittest.TestCase):
    def setUp(self):
        self.pins, self.rows = read(HERE / "trials.jsonl")
        self.stock = self.arm("stock")["cycles"]
        self.probe = self.arm("inline-probe")["cycles"]

    def arm(self, name):
        return next(row for row in self.rows if row["server"] == name)

    def rejected(self):
        with self.assertRaises(ValueError):
            check(self.pins, self.rows)

    def test_complete(self):
        self.assertEqual(len(self.rows), 20)
        check(self.pins, self.rows)

    def test_missing_start(self):
        self.rows.pop()
        self.rejected()

    def test_duplicate_arm(self):
        self.rows[-1] = self.rows[0].copy()
        self.rejected()

    def test_wrong_binary(self):
        self.arm("inline-probe")["binary"] = self.arm("inline")["binary"]
        self.rejected()

    def test_missing_nginx_worker(self):
        self.arm("nginx")["processes"] -= 1
        self.rejected()

    def test_missing_cycle(self):
        self.stock.pop(1)
        self.rejected()

    def test_missing_timed_get(self):
        self.stock[1]["checked"] -= 1
        self.rejected()

    def test_early_disconnect(self):
        self.stock[1]["end"]["peers"] = 999
        self.rejected()

    def test_missing_final_get(self):
        self.stock[-1]["final_checked"] -= 1
        self.rejected()

    def test_incomplete_drain(self):
        self.stock[0]["drained"]["peers"] = 1
        self.rejected()

    def test_short_quiet_period(self):
        self.stock[-1]["quiet_ns"] = 1_999_999_999
        self.rejected()

    def test_inconsistent_pss(self):
        self.stock[-1]["quiet"]["pss"]["Pss_Anon"] += 1000
        self.rejected()

    def test_missing_collection_snapshot(self):
        del self.probe[-1]["collected"]
        self.rejected()

    def test_no_full_collection(self):
        last = self.probe[-1]
        last["collected"]["gc"]["collections"][2] = last["quiet"]["gc"]["collections"][2]
        self.rejected()

    def test_allocation_regresses_between_cycles(self):
        previous = self.probe[0]["drained"]["gc"]
        self.probe[1]["warm"]["gc"]["allocated"] = previous["allocated"] - 1
        self.rejected()

    def test_collection_count_regresses(self):
        previous = self.probe[1]["end"]["gc"]
        self.probe[1]["drained"]["gc"]["collections"][0] = previous["collections"][0] - 1
        self.rejected()

    def test_stale_allocation_sample(self):
        self.probe[0]["end"]["gc"]["allocated"] = self.probe[0]["warm"]["gc"]["allocated"]
        self.rejected()

    def test_wrong_client_clock_type(self):
        self.stock[0]["client_cpu_ns"] = True
        self.rejected()

    def test_duplicate_wave_sequence(self):
        self.stock[1] = self.stock[0].copy()
        self.rejected()

    def test_probe_in_ordinary_run(self):
        self.stock[-1]["quiet"]["gc"] = self.probe[-1]["quiet"]["gc"]
        self.rejected()
