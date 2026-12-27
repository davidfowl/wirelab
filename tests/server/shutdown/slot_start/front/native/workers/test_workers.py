from copy import deepcopy
import json
import unittest

from .capture import order, verify_pool
from .replay import checked, CLOCKS, decisions, HERE


class Workers(unittest.TestCase):
    def test_schedule(self):
        points = list(order())
        self.assertEqual(720, len(points))
        self.assertEqual(46_440, sum(p[4] for p in points))
        self.assertCountEqual(points, order(reverse=True))
        self.assertNotEqual(points[0], next(order(reverse=True)))

    def test_omitted_setting(self):
        row = dict(mode="omit", before=2, oldIO=1, workers=2, io=1, returnedWorkers=1, drained=3)
        with self.assertRaisesRegex(ValueError, "wrong worker minimum"):
            verify_pool(row, "omit")

    def test_setup_can_reverse_an_apparent_win(self):
        group = []
        for i in range(90):
            tuning = i % 15 < 5
            arm = "prepare" if tuning else "direct"
            metrics = dict.fromkeys(CLOCKS, 90 if tuning else 100)
            if tuning:
                metrics["last_from_decision"] += 20
            group.append(((i // 5, "overlap", arm, 128, i % 5), metrics))
        self.assertEqual((6, 0), decisions(group, []))


class Archive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (HERE / "first.jsonl").open() as stream:
            cls.rows = list(map(json.loads, stream))

    def test_complete(self):
        self.assertEqual(720, len(list(checked(self.rows))))

    def test_faults(self):
        for field, value in (("workers", 2), ("mode", "default"), ("oldIO", 0), ("jit", False),
                             ("io", -1), ("serverGC", False), ("returnedWorkers", True)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                next(checked([dict(self.rows[0], **{field: value})]))
        for field, value in (("decision", 0), ("calls", 2), ("last", 0)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                row = deepcopy(self.rows[0])
                row["target"][field] = value
                next(checked([row]))

    def test_missing_or_duplicate(self):
        with self.assertRaises(ValueError):
            list(checked(self.rows[:-1]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            list(checked([self.rows[0], dict(self.rows[0], point=self.rows[1]["point"])]))

    def test_consistent_hash_rewrite_is_invisible(self):
        rows = deepcopy(self.rows)
        for row in rows:
            row["hashes"]["aot/Cold"] = "0" * 64
        self.assertEqual(720, len(list(checked(rows))))

    def test_effective_minimum_does_not_prove_four_active_workers(self):
        row = dict(self.rows[0], returnedWorkers=1, drained=2)
        next(checked([row]))

    def test_private_controls(self):
        for name in ("smoke", "omit"):
            with (HERE / (name + ".jsonl")).open() as stream:
                schedule = order(smoke=True, omit=name == "omit")
                for point, row in zip(schedule, map(json.loads, stream), strict=True):
                    self.assertEqual(list(point), row["point"])
                    self.assertEqual(row["hashes"], self.rows[0]["hashes"])
                    self.assertEqual(row["jit"], point[3] == "jit")
                    self.assertEqual(row["target"]["calls"], point[4])
                    if name == "omit":
                        self.assertEqual(row["workers"], 2)
                        with self.assertRaisesRegex(ValueError, "wrong worker minimum"):
                            verify_pool(row, "omit")
                    else:
                        verify_pool(row, point[0])
