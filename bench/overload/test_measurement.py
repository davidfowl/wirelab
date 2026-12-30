import asyncio
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import process_time_ns
import os
from unittest import TestCase
from unittest.mock import patch

from . import load, report, run, sample


class Adapter(TestCase):
    def test_rattle_needs_a_separate_matching_verdict(self):
        with TemporaryDirectory() as folder:
            binary = Path(folder) / "overload"
            binary.write_bytes(b"adapter")
            verdict = binary.with_suffix(".verdict")
            with patch.dict(run.PROGRAMS, rattle=[binary]):
                with self.assertRaises(FileNotFoundError):
                    run.identity("rattle")
                verdict.write_bytes(b"different")
                with self.assertRaisesRegex(ValueError, "differs"):
                    run.identity("rattle")
                verdict.write_bytes(binary.read_bytes())
                files = run.identity("rattle")
                self.assertEqual(files["overload"], files["overload.verdict"])
                verdict.unlink()
                verdict.hardlink_to(binary)
                with self.assertRaisesRegex(ValueError, "separate"):
                    run.identity("rattle")


class Readings(TestCase):
    def test_process_domain(self):
        before = process_time_ns()
        point = sample.read(os.getpid())
        self.assertLessEqual(before, point.cpu_ns)
        self.assertLessEqual(point.cpu_ns, process_time_ns())
        self.assertGreater(point.rss_bytes, 0)

    def test_units_saturation_and_unavailable(self):
        origin = sample.Counters(0, 100, 1)

        def pair(t=200_000_000, used=32_000_000, rss=951, cpu=200, memory=1001):
            end = sample.Counters(t, 100 + used, rss)
            return sample.normalize(origin, end, cpu, memory, run.LIFETIME)

        self.assertEqual(pair(), (800, 950))
        self.assertEqual(pair(used=100_000_000, rss=3000), (1000, 1000))
        self.assertEqual(pair(used=0), (0, 950))
        for invalid in [pair(t=0), pair(t=run.LIFETIME), pair(used=-1), pair(rss=0),
                        pair(cpu=0), pair(memory=0)]:
            self.assertIsNone(invalid)

    def test_no_catch_up_after_stall(self):
        config = Namespace(millicores=200, mib=128)
        point = sample.Counters(900_000_000, 1, 1)
        self.assertIsNone(run.fresh(sample.Counters(0, 0, 1), point, config, True))
        for _ in range(3):
            following = sample.Counters(point.time_ns + 100_000, 1, 1)
            self.assertIsNone(run.fresh(point, following, config, False))
            point = following
        self.assertIsNone(run.fresh(None, point, config, False))


class Delivery(TestCase):
    def test_error_and_fast_refusal_are_not_goodput(self):
        group = load.Bucket("sustained", 4)
        group.record(0, "success", 0, 1, 200_000)
        group.record(1, "refused", 0, 1, 200)
        group.record(2, "error", 0, 1, 500)
        group.errors["TimeoutError"] += 1
        with self.assertRaises(ValueError):
            load.summary([group])
        group.outcomes["skipped"] += 1
        report = load.summary([group])
        self.assertEqual(report["successful"], 1)
        self.assertEqual(report["success_p99_us"], 200)
        self.assertEqual(report["min_lane"], 0)
        refused = load.Bucket("sustained", 1)
        refused.record(3, "refused", 0, 1, 1)
        self.assertIsNone(load.summary([refused])["success_p99_us"])

    def test_unmatched_pairs(self):
        queue = dict(owners=8, connect_send_us=2, queue_wait_us=3, service_upper_us=5, total_us=10)
        arm = dict(queue=queue, mode="fixed", server="blood", round=1, millicores=200,
                   mib=128, interval_ns=run.INTERVAL, artifacts={"listener": "one"},
                   windows=[dict(phase="burst", offered=80)])
        with self.assertRaisesRegex(ValueError, "unmatched"):
            report.validate([arm])
        other = dict(arm, mode="adaptive")
        with self.assertRaisesRegex(ValueError, "unmatched"):
            report.validate([arm, dict(other, windows=[dict(phase="burst", offered=40)])])
        with self.assertRaisesRegex(ValueError, "artifact"):
            report.validate([arm, dict(other, artifacts={"listener": "two"})])

    def test_late_delivery_and_relapse(self):
        ordinary = dict(phase="recovery", successful=8, offered=8, closing_200=0, last_us=1)
        rows = [ordinary, ordinary, dict(ordinary, last_us=1_475_000)]
        self.assertEqual(run.recovery(rows), 1475)
        for bad in (dict(ordinary, successful=7), dict(ordinary, closing_200=1)):
            self.assertIsNone(run.recovery(rows + [bad, ordinary, ordinary]))
            self.assertEqual(run.recovery([ordinary] * 3 + [bad] + [ordinary] * 3), 1400)

    def test_read_whole_response(self):
        async def check(data):
            reader = asyncio.StreamReader()
            reader.feed_data(data)
            reader.feed_eof()
            return await load.response(reader)

        ok = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"
        refused = b"HTTP/1.1 503 \r\nConnection: close\r\nContent-Length: 0\r\n\r\n"
        self.assertEqual(asyncio.run(check(ok)), ("success", False))
        self.assertEqual(asyncio.run(check(refused)), ("refused", True))
        for wrong in (ok[:-1], ok[:-1] + b"x", refused + b"x", refused.replace(b"close", b"keep-alive")):
            with self.assertRaises((ValueError, EOFError)):
                asyncio.run(check(wrong))


class Recording(TestCase):
    """Preserve failure data as well as the successful exchanges."""

    def test_archived_measurements(self):
        import csv
        import json

        folder = run.HERE / "results"
        self.assertEqual(len(report.replay(folder)), 8 * 7)
        trials = json.loads((folder / "trials.json").read_text())
        builds = {row["server"]: row["artifacts"] for row in trials}
        self.assertEqual(len(builds), 2)
        pairs = [(r["round"], r["server"], r["mode"]) for r in trials]
        for server in builds:
            for number in (1, 2):
                self.assertEqual(pairs.index((number, server, "fixed")) <
                                 pairs.index((number, server, "adaptive")), number == 1)

        records = [json.loads(s) for s in (folder / "memory.jsonl").read_text().splitlines()]
        self.assertCountEqual([(r["server"], r["mode"]) for r in records],
                              [(s, m) for _, s, m in pairs])
        for record in records:
            self.assertEqual(record["artifacts"], builds[record["server"]])
            pair = sample.normalize(sample.Counters(*record["start"]), sample.Counters(*record["end"]),
                                    record["millicores"], record["memory_bytes"], run.LIFETIME)
            self.assertEqual(list(pair), record["pressure"])
            self.assertLess(pair[0], 600)
            self.assertEqual(pair[1], 1000)
            self.assertEqual(record["queue"]["owners"], 8)
            self.assertLess(record["all_finished_us"] * 1000, run.LIFETIME)
            self.assertEqual(record["waiter_status"], 503 if record["mode"] == "adaptive" else 200)
            self.assertEqual(record["after_expiry"], 200)

        with (folder / "connections.csv").open() as f:
            controls = list(csv.DictReader(f))
        for server in builds:
            for rate in (4800, 200):
                group = [r for r in controls if r["server"] == server and int(r["scheduled_per_s"]) == rate]
                self.assertEqual([r["close"] for r in group], ["False", "True", "True", "False"])
                for row in group:
                    self.assertEqual(int(row["successful"]) + int(row["skipped"]), 2 * rate)
                    self.assertEqual(int(row["refused"]), 0)
                    self.assertEqual(json.loads(row["errors"]), {})
                    self.assertGreater(int(row["cpu_ns"]), 0)
                    if row["close"] == "True":
                        self.assertEqual(row["successful"], row["closing_200"])
