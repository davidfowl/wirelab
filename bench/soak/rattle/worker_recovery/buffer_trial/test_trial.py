from unittest import TestCase

from ..current_bursts.report import load
from ..long_run.replay import verify
from . import compare, edges


class Reservations(TestCase):
    def test_capacity_boundaries(self):
        rows = edges.replay(compare.HERE / "edges.csv")
        self.assertEqual(len(rows), 46)
        self.assertEqual(len([r for r in rows if int(r[1]) == edges.LIMIT]), 20)

    def test_spare_byte(self):
        plan = [(0, edges.STAGE, 0, 123)]
        with self.assertRaisesRegex(ValueError, "spare fixed"):
            edges.verify([(*plan[0], edges.STAGE, edges.STAGE + 1)], plan)

    def test_both_orders(self):
        rows = compare.replay(compare.HERE)
        self.assertEqual([(r["work"], r["build"]) for r in rows], list(compare.SCHEDULE))
        self.assertEqual([r["served"] for r in rows], [1296] * 8)
        self.assertEqual([r["cold_miss"] for r in rows], [1] * 8)
        self.assertEqual([r["over"] for r in rows], [1, 0, 0, 1, 0, 0, 0, 0])
        self.assertEqual([r["growth_miss"] for r in rows], [1, 0, 0, 0, 1, 1, 1, 1])

    def test_pin_publications(self):
        attempts, samples, waves = load(compare.HERE)
        attempts[1]["sha256"] = attempts[0]["sha256"]
        with self.assertRaisesRegex(ValueError, "changed binary"):
            verify(attempts, samples, waves, schedule=compare.SCHEDULE)

    def test_unchanged_paths(self):
        checks = edges.replay(compare.HERE / "edges.csv")
        controls = [row for row in checks if row[0] == "1" or int(row[1]) < edges.STAGE]
        self.assertEqual(len(controls), 33)
        self.assertTrue(all(row[4] == row[5] for row in controls))

    def test_chart(self):
        from .chart import render
        chart = render(compare.HERE)
        self.assertEqual(chart.count("<polyline"), 8)
        self.assertEqual(chart, (compare.HERE / "quiet.svg").read_text())
