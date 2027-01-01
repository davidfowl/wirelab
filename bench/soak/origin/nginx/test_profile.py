"""Offline controls for the nginx comparison and its retained misses."""
from copy import deepcopy
import gzip
import json
from unittest import TestCase

from . import measure, report
from .check import routes


class Profile(TestCase):
    def test_keep_the_profiles_separate(self):
        text = measure.ORIGIN.read_text()
        baseline = measure.PACED.read_text()
        self.assertIn("proxy_set_header Connection close;", baseline)
        self.assertNotIn("X-WireLab-Upstream", text)
        timed = measure.instrument(text)
        self.assertNotIn("access_log attempts.log origin;", timed)
        self.assertEqual(timed.count("add_header X-WireLab-Upstream "), 1)
        for setting in ("limit_conn origin 56;", "proxy_next_upstream off;", "proxy_request_buffering off;",
                        "proxy_buffering off;", "keepalive 2;", "keepalive_timeout 250ms;",
                        'proxy_set_header Connection "";'):
            self.assertEqual(text.count(setting), 1)
            self.assertEqual(timed.count(setting), 1)
        with self.assertRaises(ValueError):
            measure.instrument(timed)

    def test_log_distinguishes_local_and_origin_refusals(self):
        _, rows = routes(["123 GET /echo REJECTED - - 503 0.001 -",
                          "456 POST /sum PASSED 127.0.0.1:12345 503 503 0.003 0.002"])
        self.assertIn("REJECTED - - 503", rows[0])
        self.assertIn("PASSED 127.0.0.1:12345 503 503", rows[1])
        with self.assertRaises(ValueError):
            routes(["123 GET /echo REJECTED - - 503 0.001 0.000"])

    def test_hosted_comparison(self):
        root = report.HERE / "hosted"
        rows = report.compare(root, hosted=True)
        self.assertEqual(rows, list(map(json.loads, (root / "score.jsonl").read_text().splitlines())))
        self.assertEqual(sum(r["checked"] for r in rows), 11979)
        self.assertEqual(sum(r["refused"] for r in rows), 21)
        self.assertTrue(all(not (r["skipped"] or r["misses"] or r["exit"] or r["errors"]) for r in rows))
        _, summary = map(json.loads, gzip.decompress((root / "a1.jsonl.gz").read_bytes()).splitlines())
        before, after = (summary["cost"][key] for key in ("before", "after"))
        for key in ("pid", "group_inode"):
            changed = deepcopy(after)
            changed["origin"][key] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.check_limits(before, changed)
        with self.assertRaisesRegex(ValueError, "missing hosted"):
            report.check_limits({}, after)

    def test_measurements(self):
        root = report.HERE / "results"
        with self.assertRaisesRegex(ValueError, "expected hosted"):
            report.compare(root, hosted=True)
        rows = report.compare(root)
        self.assertEqual([r["name"] for r in rows], list(measure.ORDER))
        for row in rows:
            self.assertEqual(row["skipped"] + row["refused"] + row["checked"], 3000)
            self.assertGreater(row["nginx_ns"], 0)
            self.assertGreater(row["origin_ns"], 0)
            if row["skipped"]:
                self.assertIn("unsent or failed offers", row["misses"])
        _, summary = map(json.loads, gzip.decompress((root / "b1.jsonl.gz").read_bytes()).splitlines())
        before, after = (summary["cost"][key] for key in ("before", "after"))
        for key in ("pid", "start_ticks", "group_inode", "cpu_ns"):
            changed = deepcopy(after)
            changed["nginx"][1][key] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                report.cost(before, changed)
