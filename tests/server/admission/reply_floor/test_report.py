"""Change one recorded fact at a time. Replay must keep the original gates."""
import json
from pathlib import Path
from unittest import TestCase

from .report import missed, read

HERE = Path(__file__).parent


class Replay(TestCase):
    def setUp(self):
        self.settings = json.loads((HERE / "builds.json").read_text())
        self.rows = list(map(json.loads, (HERE / "summary.jsonl").read_text().splitlines()))
        read(self.settings, self.rows)

    def reject(self):
        with self.assertRaises(ValueError):
            read(self.settings, self.rows)

    def test_dropped_pair(self):
        self.rows.pop()
        self.reject()

    def test_order(self):
        self.rows.reverse()
        self.reject()

    def test_application(self):
        self.settings["builds"]["300"]["Example.dll"] = "different"
        self.reject()

    def test_swapped_assembly(self):
        self.rows[0]["library"] = self.rows[1]["library"]
        self.reject()

    def test_hiding_unattempted_work(self):
        self.rows[0]["replies"] -= 1
        self.rows[0]["unattempted"] += 1
        self.reject()

    def test_idle_target(self):
        row = self.rows[0]
        for k, v in (("fresh_ms", 1000), ("fresh_eof_ms", 98.9), ("silent_ms", None)):
            with self.subTest(key=k):
                row["idle"] = dict(errors=[], fresh_ms=999, silent_ms=999, fresh_eof_ms=99)
                row["idle"][k] = v
                self.reject()
                row["idle"]["errors"].append("admission failed")
                self.assertTrue(missed(row))
