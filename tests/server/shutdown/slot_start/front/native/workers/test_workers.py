import unittest

from .capture import order, verify_pool
from .replay import CLOCKS, decisions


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
