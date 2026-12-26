"""Check the static panel using only synthetic attempts."""
import unittest
from xml.etree import ElementTree

from .chart import render


def sample(run=1, attempt=1, status="pass", **changes):
    metrics = dict(rate=6512, p99=8.75, peak=158, growth=-3.25)
    metrics.update(changes)
    return dict(run=run, attempt=attempt, status=status, metrics=metrics)


class Chart(unittest.TestCase):
    def test_single_attempt(self):
        panel = ElementTree.fromstring(render([sample()]))
        self.assertEqual(panel.get("role"), "img")
        self.assertIn("1 soak attempt", panel.findtext("{*}title"))
        self.assertIn("Run 1 · attempt 1, pass", panel.findtext("{*}desc"))
        self.assertFalse(panel.findall("{*}line"))
        labels = [node.text for node in panel.findall("{*}text")]
        for value in ("6,512", "8.75", "158", "-3.25"):
            self.assertEqual(labels.count(value), 2)  # Flat scale and latest value.

    def test_no_interpolation_across_gaps(self):
        rows = [sample(), sample(2, status="fail", peak=169),
                sample(3, status="incomplete", peak=999),
                sample(3, attempt=2), sample(4)]
        panel = ElementTree.fromstring(render(rows))
        description = panel.findtext("{*}desc")
        self.assertIn("Run 2 · attempt 1, fail", description)
        self.assertIn("Peak RSS (MiB) 169", description)
        self.assertIn("Run 3 · attempt 1, incomplete, no data", description)
        self.assertNotIn("999", description)
        self.assertIn("Run 3 · attempt 2, pass", description)
        lines = panel.findall("{*}line")
        self.assertEqual(len(lines), 8)  # Two adjacent pairs on each scale.
        left, right = lines[:2]
        self.assertLess(float(left.get("x2")), float(right.get("x1")))

    def test_failure_without_measurements_keeps_latest_blank(self):
        failed = dict(sample(2, status="fail"), metrics=None)
        panel = ElementTree.fromstring(render([sample(), failed]))
        self.assertIn("fail, no data", panel.findtext("{*}desc"))
        labels = [node.text for node in panel.findall("{*}text")]
        self.assertIn("Fail (1)", labels)
        self.assertEqual(labels.count("—"), 4)
        self.assertFalse(panel.findall("{*}line"))

    def test_empty_history(self):
        for rows in ([], [sample(status="incomplete")]):
            panel = ElementTree.fromstring(render(rows))
            self.assertIn("No complete samples", list(panel.itertext()))
            self.assertFalse(panel.findall("{*}line"))

    def test_invalid_measurement(self):
        for value in (float("nan"), float("inf"), True, "invalid", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                render([sample(p99=value)])
