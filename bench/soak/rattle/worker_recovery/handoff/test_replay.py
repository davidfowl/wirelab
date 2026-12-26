"""Controlled changes to a recorded handoff and to synthetic worker intervals."""
from pathlib import Path
from unittest import TestCase

from ..report import read
from .replay import Worker, overlap, steady_for_start, summarize, uploads_for_start, workers

DATA = Path(__file__).with_name("records")


class Replay(TestCase):
    def setUp(self):
        self.lines = (DATA / "workers-1.txt").read_text().splitlines()
        self.digest = self.lines[0].split()[-1]
        self.ports = workers(self.lines, "cleanup", self.digest)

    def rows(self, name):
        return [r for r in read(DATA, name + ".csv") if r["start"] == 1]

    def test_records(self):
        for folder in (DATA, DATA.with_name("review")):
            self.assertEqual(sum(t["served"] for t in summarize(folder)), 1296)

    def test_swapped_waves(self):
        rows = self.rows("uploads")
        for row in rows:
            if row["period"] == 0:
                row["wave"] = 2 - row["wave"]
        with self.assertRaisesRegex(ValueError, "wave chronology"):
            uploads_for_start(rows, self.ports, self.rows("gets"))

    def test_early_reuse(self):
        lines = ["Rattle soak SHA-256 x", "worker 3 40 2 1 1 1 3 9", "worker 3 41 2 1 1 8 10 11"]
        with self.assertRaisesRegex(ValueError, "before finish"):
            workers(lines, "cleanup", "x")

    def test_relabel(self):
        with self.assertRaisesRegex(ValueError, "cleanup rule"):
            workers(self.lines, "retire", self.digest)

    def test_no_complete_reply(self):
        rows = self.rows("gets")
        rows[0]["complete"] = 0
        with self.assertRaisesRegex(ValueError, "GET timestamps"):
            steady_for_start(rows, self.ports, self.rows("samples"))

    def test_changed_port(self):
        rows = self.rows("gets")
        rows[0]["port"] = rows[1]["port"]
        with self.assertRaisesRegex(ValueError, "steady connection"):
            steady_for_start(rows, self.ports, self.rows("samples"))

    def test_before_connect(self):
        rows = self.rows("uploads")
        port = rows[0]["port"]
        self.ports[port] = self.ports[port]._replace(accepted=rows[0]["connect"] - 1)
        with self.assertRaisesRegex(ValueError, "accept or grant"):
            uploads_for_start(rows, self.ports, self.rows("gets"))

    def test_interval_includes_scheduling(self):
        w = Worker(1, 42, 2, 1, 0, 1, 3, 7)
        self.assertEqual([overlap([w], t) for t in (2, 3, 6, 7)], [0, 1, 1, 0])
