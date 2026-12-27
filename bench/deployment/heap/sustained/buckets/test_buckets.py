"""Reject missing or altered deployments before comparing pooled readers."""
from contextlib import redirect_stdout
from io import StringIO
import json
import unittest

from . import aot
from .. import report as jit


class Buckets(unittest.TestCase):
    def setUp(self):
        def rows(name):
            return list(map(json.loads, (aot.HERE / name).read_text().splitlines()))
        self.native = rows("aot.jsonl")
        self.waves = rows("trials.jsonl")
        self.quiet = rows("idle.jsonl")

    def native_report(self):
        with redirect_stdout(StringIO()):
            aot.report(self.native)

    def test_all_replies(self):
        waves, _ = jit.read(self.waves, self.quiet)
        self.native_report()
        self.assertEqual(sum(t["checked"] for t in waves.values()), 2_592_000)
        self.assertEqual(sum(t["checked"] for t in self.native), 360_000)
        self.assertEqual({t["client"] for t in waves.values()},
                         {t["driver"] for t in self.native if not t["pad"]})

    def test_no_padding(self):
        for row in self.native:
            row["driver"] = self.native[0]["driver"]
        with self.assertRaises(ValueError):
            self.native_report()

    def test_changed_repeat(self):
        for row in self.native:
            if row["server"] == "repeat":
                row["store"] = "1" * 64
        with self.assertRaises(ValueError):
            self.native_report()

    def test_missing_replies(self):
        self.native[-1]["checked"] -= 1
        with self.assertRaises(ValueError):
            self.native_report()
        self.waves[-1]["checked"] -= 1
        with self.assertRaises(ValueError):
            jit.read(self.waves, self.quiet)

    def test_missing_launch(self):
        self.native.pop()
        with self.assertRaises(ValueError):
            self.native_report()
