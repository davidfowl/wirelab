"""Replay the C# restart evidence and check that altered observations cannot pass."""
import csv
from hashlib import sha256
import json
from unittest import TestCase
from unittest.mock import patch

from . import check


class Restart(TestCase):
    def expected_for(self, records, revision):
        load = json.loads((records / "load/dotnet.json").read_text())
        with (records / "archives.csv").open() as manifest:
            digest, = (r["sha256"] for r in csv.DictReader(manifest) if r["name"] == "load-dotnet.zip")
        nginx, = (line.split()[0] for line in (records / "interop/SHA256SUMS").read_text().splitlines()
                  if line.endswith("  peers/nginx/objs/nginx"))
        self.assertEqual(load["revision"], revision)
        return dict(server="C#", candidate=dict(load, archive_sha256=digest, root="left"),
                    app={key.split("/")[-1]: value for key, value in load["files"].items()
                         if key.endswith(".dll")}, nginx=nginx,
                    template=sha256(check.proxied.TEMPLATE.read_bytes()).hexdigest())

    def setUp(self):
        self.expected = self.expected_for(check.HERE.parent, check.REVISION)
        self.row = json.loads((check.HERE / "dotnet.json").read_text())

    def test_marks_follow_observations(self):
        trace = check.HERE.parents[3] / "spec/vigil/traces/origin_restart.trace"
        self.assertEqual(check.check(self.row, self.expected), trace.read_text())

    def test_rc9_marks_match_its_own_archive(self):
        revision = "5fcf11ef45df59f7a0766c916a72c66eeee419c3"
        records = check.HERE.parents[1] / revision[:8]
        expected = self.expected_for(records, revision)
        row = json.loads((records / "restart/dotnet.json").read_text())
        trace = (records / "restart/origin_restart.trace").read_text()
        self.assertEqual(check.check(row, expected), trace)
        self.assertIn(revision[:8], trace)
        with self.assertRaises(ValueError):
            check.check(self.row, expected)

    def test_retry_failure_and_wrong_process(self):
        row = self.row
        for target, change in (
            (row, dict(checked_after=False)),
            (row["candidate"], dict(root="longer-right")),
            (row, dict(address_in_use=False)),
            (row, dict(bind_exit=0)),
            (row, dict(bind_exit="-6")),
            (row, dict(drain_exit=False)),
            (row, dict(pids=[1, 2, 3, 3])),
            (row, dict(pids=[1, 2, -1])),
            (row, dict(log_rows=3.0)),
            (row["original_after_bind"], dict(inode=row["replacement"]["inode"])),
            (row["replacement"], dict(inode=row["original"]["inode"])),
            (row, dict(lost_exit=0)),
            (row["replies"][0], dict(body_hex="")),
            (row["replies"][1], dict(status=200)),
            (row["replies"][2], dict(upstream=502)),
            (row, dict(attempt_log=row["attempt_log"].replace("502 502", "502, 200 200"))),
            (row, dict(credit=row["credit"][:-1])),
            (row["events"][4], dict(mark="rebound")),
            (row["outcomes"], dict(Completed=4)),
            (row, dict(drain_exit=1)),
        ):
            with self.subTest(change=change), patch.dict(target, change), self.assertRaises(ValueError):
                check.check(row, self.expected)
