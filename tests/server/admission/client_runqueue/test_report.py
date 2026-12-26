import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import report, summary


def raw():
    # The middle sleep is retained. The last has no following attempt.
    return {"clients": [dict(
        sends=[0, 0, 30_000_000, 140_000_000], replies=[0, 0, 30_000_000, 140_000_000],
        sleep=[[0, 30_000_000], [30_000_000, 140_000_000], [140_000_000, 170_000_000]],
        markers=[[0, 30_000_000, 30_000_000, 30_000_000, 30_000_000, 0, 0, 1],
                 [30_000_000, 60_000_000, 60_000_000, 60_000_000, 140_000_000, 1, 1, 2],
                 [140_000_000, 170_000_000, 170_000_000, 170_000_000, 170_000_000, 0, 2, 2]])]}


def record(trace, arm="queue"):
    with TemporaryDirectory() as work, patch.object(report.receipt, "record", return_value={"misses": []}):
        folder = Path(work)
        path = folder / "clients.json"
        path.write_text(json.dumps(trace))
        row = report.record(folder, {}, "trial", "pipelined", arm)
        if json.loads(path.read_text()) != trace:
            raise AssertionError("capture changed")
        return row


def saved():
    rows = map(json.loads, (report.restore.HERE / "first.jsonl").read_text().splitlines())
    return next(r for r in rows if r["name"] == "2-pipelined-restore")


class Runqueue(unittest.TestCase):
    def test_remaining_sleeps(self):
        rows = map(json.loads, Path(__file__).with_name("results.jsonl").read_text().splitlines())
        name = "2-pipelined-queue"
        row = next(r for r in rows if r.get("name") == name)
        record = next(s for s in row["retained"] if s[:2] == [51, 10])
        # Shift every clock reading together, keeping the thread CPU delta.
        # Even at zero reply latency, sleeps 11..40 and the trailing one must fit.
        for extra in (0, 1):
            delta = row["after"][0] - 31 * 30_000_000 + extra - record[4]
            record[2] = [v if i == 6 else v + delta for i, v in enumerate(record[2])]
            record[3] += delta
            record[4] += delta
            if extra:
                with self.assertRaisesRegex(ValueError, "remaining sleeps"):
                    report.check(row, name, "queue")
            else:
                report.check(row, name, "queue")

    def test_metrics(self):
        row = dict(saved(), waits=[])
        for value in (-1, float("nan"), float("inf"), row["reply_ms"]["100"] + 1):
            bad = dict(row, reply_ms={**row["reply_ms"], "99": value})
            with self.subTest(value=value), self.assertRaises(ValueError):
                report.check(bad, row["name"], "restore")

    def test_selection(self):
        for first, last, wait, expected in (
                (5, 10, 6, (0, 0)), (20, 22, 6, (6, 6)), (0, 30, 6, (0, 6)),
                (15, 15, 6, (1, 5)), (15, 16, 10, (5, 6)), (15, 16, 11, None)):
            with self.subTest(first=first, last=last, wait=wait):
                _, result = summary.selection(10, 20, first, last, wait)
                self.assertEqual(result, expected)
        with self.assertRaises(ValueError):
            summary.selection(10, 20, 12, 11, 1)

    def test_alignment(self):
        trace = raw()
        measured = record(trace)
        self.assertEqual(measured["waits"], [[1, 2]])
        self.assertEqual(measured["retained"][0][:2], [0, 3])
        with self.assertRaises(ValueError):
            record(trace, "restore")
        for marker in trace["clients"][0]["markers"]:
            del marker[6:]
        with self.assertRaises(ValueError):
            record(trace)
        self.assertEqual(record(trace, "restore"), dict(measured, waits=[]))

    def test_excluded(self):
        for index, pair in [(0, [-1, 0]), (0, [False, 0]), (0, [0, 2]), (2, [1, 3]),
                            (2, [3, 2]), (2, [2, 2**63])]:
            trace = raw()
            trace["clients"][0]["markers"][index][6:] = pair
            with self.subTest(index=index, pair=pair), self.assertRaises(ValueError):
                record(trace)

    def test_replay(self):
        row = saved()
        name = row["name"]
        claims = list(report.receipt.check(row, name))
        self.assertEqual(report.check(dict(row, waits=[]), name, "restore"), claims)
        name = row["name"] = "2-pipelined-queue"
        waits = [[0, 0] for _ in row["retained"]]
        self.assertEqual([s[0] for s in row["retained"][:3]], [0, 0, 1])
        # Counter deltas may exceed elapsed. Another peer has its own counter.
        waits[:2] = [[0, 10**10], [10**10, 10**10]]
        self.assertEqual(report.check(dict(row, waits=waits), name, "queue"), claims)
        for bad in (waits[:-1], waits + [[0, 0]], [[0, 10**10 + 1]] + waits[1:],
                    [[0, False]] + waits[1:], [[1]] + waits[1:], None):
            with self.assertRaises(ValueError):
                report.check(dict(row, waits=bad), name, "queue")
        with self.assertRaises(ValueError):
            report.check(dict(row, waits=waits), name, "restore")
        with self.assertRaises(ValueError):
            report.check(dict(row, waits=waits, included=0), name, "queue")


if __name__ == "__main__":
    unittest.main()
