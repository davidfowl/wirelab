"""Exercise event ordering, real pipe occupancy and known blind spots."""
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from . import capture, replay


def load(name):
    return list(map(json.loads, Path(__file__).with_name(name + ".jsonl").read_text().splitlines()))


class Visibility(unittest.TestCase):
    def setUp(self):
        self.rows = load("server")

    def test_results(self):
        windows, misses = replay.replay(self.rows)
        self.assertEqual([i for i, _ in misses], [7, 11])
        self.assertEqual([self.rows[i-1]["verdict"]["type"] for i, _ in misses],
                         ["WriterMismatch", "ShortWrite"])
        origin = round(self.rows[6]["portable"]["2"]["origin"] * replay.SECOND)
        self.assertGreater(windows[6]["3"]["lower"], origin + replay.SECOND)
        self.assertEqual(windows[5]["2"]["unread"], 1048576)
        self.assertIsNone(windows[10]["3"]["unread"])
        default = load("default")
        self.assertEqual(default[-1]["outputs"], self.rows[-1]["outputs"])
        self.assertEqual([i for i, _ in replay.replay(default)[1]], [9, 12])

    def test_repeats(self):
        for name, episode, indices in (("server-alone", self.rows, (7, 11)), ("isolated", load("default"), (12,))):
            for row, index in zip(load(name), indices, strict=True):
                original = episode[index - 1]
                self.assertEqual(row["binaries"], original["binaries"])
                self.assertEqual(row["sampled"], original["sampled"])
                self.assertEqual(row["masks"], {k: original["masks"][k] for k in ("client", "server")})
                self.assertEqual(row["before"], {})
                self.assertEqual(row["after"], {})
                self.assertTrue(row["verdict"]["restart"])
                replay.timing(row)

    def test_no_competing_reader(self):
        self.rows[5]["points"]["2"][3]["pending"] = 0
        with self.assertRaisesRegex(ValueError, "occupancy"):
            replay.replay(self.rows)

    def test_draining_before_first_reader(self):
        self.rows[10]["observation"]["draining_ms"] = 200.0
        with self.assertRaisesRegex(ValueError, "draining after first read"):
            replay.replay(self.rows)

    def test_short_prefix(self):
        self.rows[10]["points"]["3"][-1]["received"] += 1
        with self.assertRaisesRegex(ValueError, "EOF"):
            replay.replay(self.rows)

    def test_recovery_order(self):
        # Preserve this archived outcome. In share/two.jsonl row 12 the
        # same byte count and first line preceded an interrupted task.
        reports = self.rows[6]["observation"]["reports"]
        self.assertEqual(reports[1][0], "written 3")
        reports[1][0] = "interrupted 3"
        self.assertEqual([i for i, _ in replay.replay(self.rows)[1]], [7, 11])
        for wrong in ("interrupted 1", "interrupted 2", "written 2"):
            reports[1][0] = wrong
            with self.assertRaisesRegex(ValueError, "mismatch"):
                replay.replay(self.rows)

    def test_reader_order(self):
        self.rows[6]["points"]["3"][-1]["checked"] = self.rows[6]["end"]
        with self.assertRaisesRegex(ValueError, "unordered"):
            replay.replay(self.rows)

    def test_run_queue(self):
        self.rows[10]["points"]["3"][-1]["before"][2] = 0
        with self.assertRaisesRegex(ValueError, "scheduler"):
            replay.replay(self.rows)

    def test_counter_stall(self):
        clock = self.rows[5]["portable"]["2"]
        clock["after"]["blood"] = clock["before"]["blood"]
        self.assertIn((6, "no blood tick for reader 2"), replay.replay(self.rows)[1])

    def test_partial_line(self):
        # A nine-byte prefix is evidence for the first byte only.
        self.rows[5]["points"]["2"][1]["pending"] = 9
        window = replay.timing(self.rows[5])["2"]
        self.assertEqual(window["upper"], self.rows[5]["points"]["2"][1]["checked"])
        self.assertLess(window["unread"], 1048576)

    def test_writer_identity_is_unobserved(self):
        # Arrange either first line at the same read. Sampling never
        # consumes bytes. The later control read distinguishes the cases.
        for line in (b"written 2\n", b"written 3\n"):
            r, w = os.pipe()
            points = []
            with os.fdopen(r, "rb", buffering=0) as pipe, os.fdopen(w, "wb", buffering=0) as out:
                class Source:
                    def read(self, size):
                        out.write(line)
                        return b"2"
                with patch.object(capture, "MARKS", (1,)):
                    reader = capture.Reader(Source(), pipe, points)
                    self.assertEqual(reader.read(1), b"2")
                self.assertEqual(points[0]["pending"], 10)
                self.assertEqual(pipe.read(10), line)
                self.assertEqual(replay.bounds(points), (None, points[0]["checked"]))
