"""Keep the socket targets, previously missed controls and proof assumptions visible."""
from collections import Counter
import unittest

from ... import check
from ...clock.replay import read
from ..gap.identity import cost, replay
from . import load, mutations
from .replay import HERE, MS, check_wave, review, thresholds


class FloorTests(unittest.TestCase):
    def test_schedules(self):
        hashes, rows, samples = review()
        self.assertEqual(len(samples), 8)
        self.assertEqual(len(rows["controls"]), 22)
        wave_counts = Counter((w["delay_ms"], w.get("pause_ms", 0))
                              for r in rows["return"] for w in r["waves"])
        self.assertEqual(wave_counts, {(0, 0): 8, (350, 0): 8, (400, 0): 8,
                                       (550, 0): 16, (550, 200): 8})
        # A 550 ms target alone cannot justify a 50 ms delivery allowance.
        # Check actual receipt, send and handler entry on the probed sockets.
        extra = [check_wave(w)[1] for r in rows["return"] if r["kind"] == "probe"
                 for w in r["waves"] if w["delay_ms"] == 550]
        self.assertEqual(len(extra), 12)
        self.assertLess(max(extra), 50 * MS)
        previous = replay.records(replay.HERE, "identity")
        self.assertEqual(hashes["current", "plain"], previous[0]["sha256"])
        self.assertEqual(len(rows["fresh"]), 8)

    def test_separate_cpus(self):
        builds = {r["policy"]: r["sha256"] for r in read(HERE / "fresh.jsonl")}
        for r, policy in zip(read(HERE / "load.jsonl"), load.ORDER, strict=True):
            self.assertEqual((r["cpus"], r["seed"], r["policy"]), ([2, 3], 1, policy))
            self.assertEqual(r["sha256"], builds[policy])
            self.assertEqual(r["done"], [960] * 16)
            self.assertEqual(r["error"], cost.verdict(r, count=load.COUNT, limit=load.LIMIT))
            self.assertIsNone(r["error"])
            self.assertEqual(r["admission"]["count"] + r["reply"]["count"], sum(r["done"]))
            self.assertEqual(r["admission"]["count"], 16 + r["reconnects"])
            self.assertEqual(r["reconnects"], r["announced"] - r["last_announced"])
            for k in ("admission", "reply"):
                self.assertTrue(0 < r[k]["p99_ms"] <= r[k]["max_ms"])
            for k in ("elapsed_ns", "server_ns", "client_ns", "before_kib", "after_kib", "peak_kib"):
                self.assertGreater(r[k], 0)

    def test_recent_override(self):
        mine = 10 * MS
        now = mine + 600 * MS
        triples = [(mine, now, moved) for moved in
                   (0, mine - 1, now - 100 * MS, now - 100 * MS + 1, now + 1)]
        self.assertEqual(thresholds(triples), [(100 * MS, 600 * MS)] * 3 + [(1000 * MS,) * 2] * 2)

    def test_controls_do_not_mean_the_same_thing(self):
        poll, both, indirect, direct = read(HERE / "mutations.jsonl")
        self.assertEqual([r["change"] for r in (poll, both, indirect)], list(mutations.CASES))
        self.assertIsNone(poll["observed"])
        self.assertGreaterEqual(poll["idle_ms"], 600)
        self.assertEqual(both["observed"], "idle connection retired early")
        self.assertEqual(indirect["expected"], check.SILENT)
        self.assertEqual(indirect["observed"], check.violation("crowded", indirect["result"]))
        self.assertEqual(indirect["observed"], "no close at all")
        self.assertEqual(indirect["sha256"], direct["sha256"])
        self.assertEqual(direct["observed"], "A did not announce close")
