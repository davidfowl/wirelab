"""Keep work, quota and scheduling checks separate."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import build, replay as r


class Lazy(TestCase):
    def setUp(self):
        self.rows = r.events()
        self.quota = r.timing.read(r.HERE/"quota.jsonl")

    def test_nested_temp(self):
        with TemporaryDirectory() as temp:
            subprocess.run(["git", "init", "-q", temp], check=True)
            tree = Path(temp)/"inner"
            tree.mkdir()
            with self.assertRaisesRegex(ValueError, "outside a Git"):
                build.outside_git(tree)

    def test_same_work(self):
        self.assertEqual(r.work(self.rows), (1094, 33, 115, 16384))
        r.quota(self.quota)

    def test_negative_builds(self):
        # Reuse the actual measurements from the two variants that
        # return the same replies but forget the cursor or copy twice.
        previous = r.baseline.replay.archive(r.baseline.HERE)
        for arm in ("forget", "recopy", "cursor"):
            with self.subTest(arm=arm):
                altered = [dict(row, variant="lazy", binary=r.TRACE)
                           for row in previous if row["variant"] == arm]
                with self.assertRaisesRegex(ValueError, "saved work"):
                    r.work(altered)

    def test_stale_start(self):
        self.quota[0]["paused"][1][3] = 59
        with self.assertRaisesRegex(ValueError, "quota pause"):
            r.quota(self.quota)

    def test_extra_copy(self):
        self.quota[0]["paused"][2][9] = 62
        with self.assertRaisesRegex(ValueError, "quota pause"):
            r.quota(self.quota)

    def test_early_close(self):
        self.quota[2]["closes"] = [99]
        with self.assertRaisesRegex(ValueError, "final response"):
            r.quota(self.quota)

    def test_missing_eof(self):
        self.quota[2]["eof"] = False
        with self.assertRaisesRegex(ValueError, "final response"):
            r.quota(self.quota)

    def test_wrong_build(self):
        self.quota[0]["binary"] = r.PLAIN["lazy"]
        with self.assertRaisesRegex(ValueError, "quota build"):
            r.quota(self.quota)

    def test_fresh_trials(self):
        with r.pair():
            self.assertEqual(sum(map(len, r.samples(r.timing.archive(r.HERE)).values())), 128)

    def test_same_binary_relabelled(self):
        data = r.timing.archive(r.HERE)
        for row in data["shared"]:
            row["binary"] = r.PLAIN["copy"]
        with r.pair(), self.assertRaisesRegex(ValueError, "ordinary build"):
            r.samples(data)

    def test_changed_workload(self):
        data = r.timing.archive(r.HERE)
        row = next(row for row in data["apart"] if row["case"] == "prompt")
        row["load"] = "f"*64
        with r.pair(), self.assertRaisesRegex(ValueError, "client build"):
            r.samples(data)

    def test_quota_residuals(self):
        data = r.timing.archive(r.HERE)
        row = next(row for row in data["shared"] if row["case"] == "prompt")
        for count in (396, 404):
            row["dials"] = count
            with r.pair(), self.assertRaisesRegex(ValueError, "request accounting"):
                r.samples(data)
        for count in (397, 403):
            row["dials"] = count
            with r.pair():
                r.samples(data)

    def test_strict_limit(self):
        data = r.timing.archive(r.HERE)
        row = next(row for row in data["apart"] if row["case"] == "fragments")
        row["periods"][0][1] = r.timing.TARGET
        with r.pair(), self.assertRaisesRegex(ValueError, "probe"):
            r.samples(data)
