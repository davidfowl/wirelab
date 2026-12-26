"""Challenge both the kernel observation and the joined trial checks."""
import json
import os
from pathlib import Path
import unittest

from . import capture, replay

HERE = Path(__file__).parent


class Pipe(unittest.TestCase):
    def test_snapshots_do_not_consume_bytes(self):
        for line in (b"written 2\n", b"interrupted 1\n", b"interrupted 3\n"):
            with self.subTest(line=line):
                r, w = os.pipe()
                with os.fdopen(r, "rb", buffering=0) as reader, os.fdopen(w, "wb", buffering=0) as writer:
                    self.assertEqual(capture.snapshot(reader)["pending"], 0)
                    writer.write(line[:-1])
                    self.assertEqual(capture.snapshot(reader)["pending"], len(line) - 1)
                    writer.write(b"\n")
                    self.assertEqual(capture.snapshot(reader)["pending"], len(line))
                    self.assertEqual(reader.readline(), line)

    def test_fragmented_line(self):
        row = dict(lines=[["draining", 1], ["written 2", 10], ["written 3", 20], ["interrupted 1", 30]],
                   writers=[dict(printing=21, printed=22), dict(printing=4, printed=8),
                            dict(printing=12, printed=13)], client={"2": [[1], [3]]})
        report = dict(before=[5], checked=6, after=[9], line="written 2", pending=9)
        self.assertFalse(replay.snapshot(row, "2", report))
        report["pending"] = 10
        self.assertTrue(replay.snapshot(row, "2", report))


class Episode(unittest.TestCase):
    def setUp(self):
        self.rows = list(map(json.loads, (HERE / "native.jsonl").read_text().splitlines()))
        self.row = self.rows[2]

    def rejects(self, pattern):
        with self.assertRaisesRegex(ValueError, pattern):
            replay.replay(self.rows)

    def test_original(self):
        self.assertEqual(len(replay.replay(self.rows)), 8)

    def test_build_exit(self):
        self.rows[-1]["exits"]["blood"] = 1
        self.rejects("build did not finish")

    def test_build_not_running(self):
        read = self.row["portable"]["2"]
        read["after"]["blood"] = read["before"]["blood"]
        self.rejects("no compiler progress")

    def test_swapped_masks(self):
        self.row["masks"]["client"] = self.row["masks"]["server"]
        self.rejects("wrong affinity")

    def test_changed_library(self):
        self.row["binaries"]["library"] = "a" * 64
        self.rejects("changed probe")

    def test_missing_trial(self):
        self.rows.pop(4)
        self.rejects("incomplete series")

    def test_forgot_lf(self):
        self.row["reports"]["2"]["pending"] = 9
        self.rejects("impossible pipe count")

    def test_extra_bytes(self):
        self.row["reports"]["2"]["pending"] = 1000
        self.rejects("impossible pipe count")

    def test_wrong_line(self):
        self.row["reports"]["2"]["line"] = "written 3"
        self.rejects("differs from consumed line")

    def test_sample_before_eof(self):
        self.row["reports"]["2"]["before"][0] = self.row["reads"]["2"]["eof"] - 1
        self.rejects("unordered timestamps")

    def test_negative_wait(self):
        self.row["reports"]["2"]["after"][2] = 0
        self.rejects("scheduler counter reversed")

    def test_missed_report(self):
        del self.row["reports"]["3"]
        self.rejects("missing or extra pipe sample")
