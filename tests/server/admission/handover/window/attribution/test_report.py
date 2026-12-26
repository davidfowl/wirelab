"""Keep an incomplete timing run or a broken observation from counting as a pass."""
import unittest

from .report import records, replay, verify


class ReportTests(unittest.TestCase):
    def test_archive(self):
        totals, runs = replay()
        self.assertEqual([len(batch) for batch in runs], [50, 50])
        self.assertEqual(sum(r["batches"] for batch in runs for r in batch), 64_000)
        for policy, expected in (("current", (3273, 13, 1)), ("window", (3209, 6, 0))):
            observed = totals["fixed", policy]
            self.assertEqual((observed["samples"], observed["changed_gate"], observed["first"]), expected)
            self.assertEqual(observed["retired"], 0)

    def test_missing_observations(self):
        data = records("trace")
        row = next(r for r in data[1:] if r["case"] == "fixed")
        row.update(passed=False, error="a silent close", noticed=1, reconnects=row["reconnects"] + 1)
        with self.assertRaisesRegex(ValueError, "unexpected crowded"):
            verify("trace", data)
        row["events"] = []
        with self.assertRaisesRegex(ValueError, "missing crowded"):
            verify("trace", data)

    def test_mismatches(self):
        header, first, *rest = records("timed")
        for change, reason in [
            (dict(policy="window"), "wrong policy"),
            (dict(kind="probe"), "wrong policy"),
            (dict(events=[]), "logging mode"),
            (dict(arm="S"), "trial order"),
            (dict(batches=639), "unequal work"),
            (dict(reconnects=first["reconnects"] + 1), "wrong reconnects"),
        ]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, reason):
                verify("timed", [header, dict(first, **change), *rest])
        with self.assertRaises(ValueError):
            verify("timed", [header, first, *rest[:-1]])
        header["hashes"]["window/plain"] = header["hashes"]["current/plain"]
        with self.assertRaisesRegex(ValueError, "build mismatch"):
            verify("timed", [header, first, *rest])
