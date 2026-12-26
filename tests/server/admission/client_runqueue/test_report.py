import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from . import report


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
        for index, pair in [(0, [-1, 0]), (0, [False, 0]), (0, [0, 2]), (2, [1, 3]), (2, [3, 2])]:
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
