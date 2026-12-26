"""Check the observer's boundaries and the predictions on the retained data."""
import unittest
from unittest.mock import patch

from .capture import DIGEST
from .observe import groups, KEYS
from .replay import batches, check_model, HEADER, HERE, reconcile, replay, workers


def region(size=8, rss=4, flags="nh", name=""):
    fields = [f"0-1000 rw-p 0 00:00 0 {name}"]
    fields.extend(f"{k}: {v} kB" for k, v in zip(KEYS, (size, rss, rss, rss, 0, 0), strict=True))
    return [*fields, f"VmFlags: rd wr {flags}"]


class Observer(unittest.TestCase):
    def test_flags(self):
        for flags, name, expected in [("nh", "", "nh"), ("hg", "", "hg"),
                                      ("", "", "ordinary"), ("nh", "[stack]", "stack"),
                                      ("", "/some name", "other")]:
            (label, values), = groups(region(flags=flags, name=name))
            self.assertEqual(label, expected)
            self.assertEqual(values["AnonHugePages"], 0)

    def test_bad_region_before_aggregation(self):
        # 12 KiB out of 12 in total, but the first region alone is impossible.
        for bad in [region(4, 8) + region(), region()[:-1], region(flags="hg nh"),
                    region()[:3] + region()[2:], region()[1:], region(rss=-4)]:
            with self.assertRaises(ValueError):
                list(groups(bad))

    def test_signed_prediction(self):
        self.assertEqual(check_model([(100, 2148, 1), (100, 2156, 1), (100, 100, 0)]),
                         [-4, 4, 0])


class Records(unittest.TestCase):
    def test_evidence(self):
        for folder in ("records", "review"):
            ladder, results, rows = replay(HERE / folder)
            self.assertEqual(len(ladder), 8)
            for count, size, _ in ladder:
                self.assertEqual(size, 22560 + count * 8204)
            self.assertEqual(sum(r["served"] for r in results.values()), 3888)
            for (label, start), result in results.items():
                self.assertEqual(result["over"], 0)
                self.assertEqual(result["misses"], int(label == "small" or result["build"] == "free"))
            self.assertEqual(len(rows), 36)
            for row in rows:
                g = row["groups"]
                self.assertEqual(set(g), {"nh", "ordinary", "stack", "other"})
                self.assertEqual((row["gap"], row["residual"]), (0, 0))
                retained = row["work"] == "large" and row["build"] != "free"
                self.assertEqual(g["ordinary"]["Size"], 262268 + retained * 8 * 4608)
                self.assertEqual(g["ordinary"]["Rss"], 76 + retained * 32800)
                if row["period"]:
                    before = previous["groups"]
                    self.assertEqual(row["quiet"] - previous["quiet"], g["nh"]["Rss"] - before["nh"]["Rss"])
                    self.assertGreater(row["quiet"], previous["quiet"])
                    if row["period"] == 2:
                        self.assertEqual(g["nh"]["Size"], before["nh"]["Size"])
                previous = row

    def test_binding(self):
        folder = HERE / "records"
        results = workers(folder, DIGEST)
        for index, value, reason in [(2, "1", "order"), (3, "1", "reading"),
                                     (4, "1", "clock"), (5, str(10**18), "clock")]:
            rows = list(batches(folder / "maps.csv", HEADER))
            rows[0][0][index] = value
            with patch(__package__ + ".replay.batches", return_value=iter(rows)):
                with self.assertRaisesRegex(ValueError, reason):
                    reconcile(folder, results, 547616)
