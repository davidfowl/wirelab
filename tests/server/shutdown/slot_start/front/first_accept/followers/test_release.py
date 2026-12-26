"""Exercise the paired publication and front-worker clocks."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from ..measure import ORDER, samples
from . import stop
from .replay import check, check_handlers, release


def load(name="review"):
    return list(map(json.loads, Path(__file__).with_name(name + ".jsonl").read_text().splitlines()))


class Publication(unittest.TestCase):
    def test_stop_preserves_launch_task(self):
        with TemporaryDirectory() as tmp:
            server = Path(tmp) / "Server.cs"
            server.write_bytes((stop.ROOT / "src/csharp/Server.cs").read_bytes())
            stop.instrument_stop(server.parent)
            source = server.read_text()
        self.assertEqual(source.count("var launch = ready.Task;"), 1)
        self.assertEqual(source.count("ready.Task"), 1)
        self.assertEqual(source.count("bool decision = await (index == 0 ? first.Task : launch);"), 1)
        self.assertEqual(source.count("StopProbe.Decisions[index] = decision;"), 1)

    def test_archives(self):
        for name in ("first", "review"):
            with self.subTest(name=name):
                totals, _ = check(load(name))
                self.assertEqual(len(totals), 4)
                self.assertEqual(sum(c["total"] for c in totals.values()), 600)

    def test_bad_handler(self):
        # Both of independent_wave's changes passed the old clock checks.
        for change in ("early", "late"):
            rows = load()
            row = rows[1]
            times = dict(zip(row["columns"], row["samples"][0], strict=True))
            self.assertEqual((row["queued"], row["handoff"][0][0]), (128, 0))
            if change == "early":
                row["samples"][0][row["columns"].index("first")] = times["publish"]
            else:
                row["releases"][0][:2] = [times["joined"]] * 2
            list(samples(rows, ORDER))
            with self.assertRaisesRegex(ValueError, "handler before"):
                check(rows)

    def test_equal_ticks(self):
        check_handlers([(7, 7, 10), (7, 10, 7), (7, 7, 7)])

    def test_wrong_collector(self):
        rows = load()
        rows[2]["serverGC"] = False
        with self.assertRaisesRegex(ValueError, "server GC"):
            check(rows)

    def test_follower_too_early(self):
        t = dict(publish=1, published=2, attempt=3, joined=6)
        with self.assertRaisesRegex(ValueError, "follower started"):
            release("first", t, [2], [4, 5, 1])

    def test_release_pair(self):
        t = dict(publish=1, published=2, joined=6)
        for marks in ([1, 3, 1], [4, 3, 1], [3, 7, 1], [3, 4, 2]):
            with self.assertRaisesRegex(ValueError, "publication"):
                release("first", t, [0], marks)
        with self.assertRaisesRegex(ValueError, "extra release"):
            release("async", t, [0], [3, 4, 1])

    def test_inner_shift_is_unobserved(self):
        t = dict(publish=1, published=2, joined=6)
        for end in (4, 5):
            self.assertEqual(release("first", t, [0], [3, end, 1]), (3, end))
