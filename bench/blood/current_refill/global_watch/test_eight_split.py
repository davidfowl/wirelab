"""Retain the strict gate and challenge the cross-language evidence offline."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import eight_split as hosts, move_replay

HERE = Path(__file__).parent
MS = hosts.split.MS


def rows(reverse=False):
    path = HERE / ("eight-split-reverse.jsonl.gz" if reverse else "eight-split.jsonl.gz")
    with gzip.open(path, "rt") as stream:
        return path, list(map(json.loads, stream))


def project(row, index):
    # Floor offsets to compare below-one-second with the model's <=999 ms.
    # dispatch.path also checks order within a tick, using raw nanoseconds.
    p = hosts.dispatch.path(row["trace"])
    first = p["elapsed"] - p["tail"]
    verdict = "holds" if row["passed"] else "violates partial_admission"
    return (f'trace "{row["name"]} case {index}"\n  expect {verdict}\n'
            f'  partial_wait(1) 0\n  first_suffix(1) {first // MS}\n'
            f'  partial_verified(1) {p["elapsed"] // MS}\n')


def judge(self, records, count=16):
    tool = os.environ.get("VIGIL", move_replay.MODEL.parents[2] / "vigil/bin/vigil")
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "clients.trace"
        projection = "".join(project(r, i) for i, r in enumerate(records) if "trace" in r)
        self.assertEqual(projection.count("partial_verified"), count)
        path.write_text(projection)
        check = subprocess.run([tool, "judge", move_replay.MODEL, path, "--unit", "ms"],
                               text=True, capture_output=True, timeout=30)
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)


class SplitHosts(unittest.TestCase):
    def test_replay(self):
        for reverse, passed, losses in (
            (False, [3, 7, 11, 14, 15], [8, 28, None, None, 10, 21, None, None]),
            (True, [0, 4, 5, 9, 10, 11, 12, 15], [31, None, None, None, None, None, 27, None]),
        ):
            path, records = rows(reverse)
            with redirect_stdout(StringIO()):
                self.assertEqual(hosts.replay(path, reverse), 1)
            self.assertEqual([i for i, r in enumerate(records) if r["passed"]], passed)
            self.assertEqual([hosts.cutoff.inspect(r)[1] for r in records if "trace" in r], losses)

    def test_order_and_deadline(self):
        judge(self, rows()[1] + rows(True)[1])

    def test_early_waiter(self):
        for row in rows()[1][8:12]:
            trace = row["trace"]
            waiter = trace["waiter"]
            waiter["received"] = min(c["sends"][-1] for c in trace["clients"]) - 1
            elapsed = waiter["received"] - waiter["start"]
            row.update(waiter_ms=elapsed / MS, passed=elapsed < hosts.dispatch.LIMIT)
            with self.subTest(host=row["name"]), self.assertRaisesRegex(ValueError, "before any final suffix"):
                hosts.cutoff.inspect(row)

    def test_early_close(self):
        for row in rows()[1][8:12]:
            c = next(c for c in row["trace"]["clients"] if c.get("announced"))
            c["announced"][0] = c["reconnected"][0][0] = 39
            with self.subTest(host=row["name"]), self.assertRaisesRegex(ValueError, "early close"):
                hosts.cutoff.inspect(row)

    def test_wrong_application(self):
        _, records = rows()
        records[0]["sha256"] = hosts.PINS["rattle"]
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "changed.gz"
            with gzip.open(path, "wt") as stream:
                stream.writelines(json.dumps(r) + "\n" for r in records)
            with redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, "wrong arm"):
                hosts.replay(path)

    def test_closing_reply_and_waiter_are_different_events(self):
        for reverse, index, verified, waited in (
            (False, 10, 1_007_767_514, 1_018_344_983),
            (True, 13, 999_964_039, 1_001_486_516),
        ):
            trace = rows(reverse)[1][index]["trace"]
            waiter = trace["waiter"]
            first = min(trace["clients"], key=lambda c: c["sends"][-1])
            self.assertEqual(first["announced"], [40])
            self.assertLess(first["sent"][-1] - waiter["start"], hosts.dispatch.LIMIT)
            self.assertEqual(first["verified"][-1] - waiter["start"], verified)
            self.assertEqual(waiter["received"] - waiter["start"], waited)
        # A client can also be first to attempt without volunteering at all.
        trace = rows()[1][11]["trace"]
        first = min(trace["clients"], key=lambda c: c["sends"][-1])
        self.assertFalse(first.get("announced"))
        self.assertEqual(sum(bool(c.get("announced")) for c in trace["clients"]), 2)
