from copy import deepcopy
import unittest

from . import report


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = report.load(report.HERE / "bursts.jsonl")
        cls.predictions = report.projection(cls.rows)

    def test_progress(self):
        self.assertEqual(len(self.rows), 32)
        for row in self.rows:
            point = row["samples"][-1]
            self.assertEqual((point["warm"], point["kept"], point["load"]), (1480, 264, 131072))

    def test_invalid_samples(self):
        for reason, damage in (
            ("short idle", lambda s: s[1].update(elapsedNs=s[0]["elapsedNs"] + 999999999)),
            ("early collection", lambda s: s[1].update(command="collect")),
            ("skipped collection", lambda s: s[-1].update(left=s[-2]["right"])),
            ("dropped reply", lambda s: s[-2].update(kept=260)),
            ("wrong phase", lambda s: s[3].update(phase=4)),
            ("open at drain", lambda s: s[-2]["after"].update(established=1)),
            ("untracked connection", lambda s: s[2].update(mask=s[2]["mask"][:-1])),
            ("lost held target", lambda s: s[2].update(mask=s[2]["mask"][:-1] + "0")),
            ("target returned", lambda s: s[1].update(mask="1" * 741)),
        ):
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                row = deepcopy(self.rows[0])
                damage(row["samples"])
                report.check(row)

    def test_reused_active_slot_between_scans(self):
        row = deepcopy(self.rows[1])
        row["visits"][745] = row["visits"][741]
        with self.assertRaisesRegex(ValueError, "concurrent slot reuse"):
            report.check(row)

    def test_archived_cohort(self):
        # Only the archived runs. Live replay exposes differences.
        for r in self.rows:
            old = 741 if r["slots"] == 1024 and r["arm"] == "stock" else 0
            for s in r["samples"][-3:]:
                observed, _, _, missing, _ = report.summarize(r, s, self.predictions)
                self.assertEqual(observed, old)
                self.assertEqual(missing, 0)
            forced = r["samples"][-1]
            if r["arm"] == "stock":
                self.assertEqual(report.summarize(r, forced, self.predictions)[-1], 0)

    def test_partial_replacement(self):
        rows = report.load(report.HERE / "middle.jsonl", middle=True)
        predictions = report.projection(rows)
        self.assertEqual(len(rows), 8)
        for row in rows:
            visits = row["visits"]
            self.assertEqual(len(set(visits[:741])), 512)
            self.assertEqual(len(set(visits[741:])), 260)
            forced = row["samples"][-1]
            self.assertEqual(report.summarize(row, forced, predictions), (252, 512, 512, 0, 0))

    def test_scan_pairs(self):
        self.assertEqual((16, 0, 9, 5, 59920, 320984), report.scan_effect(self.rows))
        # Order reverses in the second batch. Pair by configuration.
        self.assertEqual(report.scan_effect(self.rows), report.scan_effect(self.rows[::-1]))

    def test_same_count_wrong_survivor(self):
        row = self.rows[0]
        forced = row["samples"][-1]
        mask = list(forced["mask"])
        old, current = mask.index("0"), mask.index("1")
        mask[old], mask[current] = "1", "0"
        different = dict(forced, mask="".join(mask))
        self.assertEqual(report.summarize(row, different, self.predictions)[-2:], (1, 1))
