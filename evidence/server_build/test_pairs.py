"""Check the full client/server matrix without running the archived programs."""
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import check, pairs, test_download


LANGUAGES = ("csharp", "blood", "rattle")
MATRIX = list(product(("echo", "trailers"), LANGUAGES, LANGUAGES))


class Pairs(TestCase):
    def setUp(self):
        fixture = test_download.Downloads()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.archives = Path(self.enterContext(TemporaryDirectory()))
        self.output = self.archives / "report.json"
        self.records = {}
        for language in check.NAMES:
            kept, self.records[language] = fixture.package(language)
            path, digest = fixture.archive(kept)
            path.rename(self.archives / f"{language}.zip")
            (self.archives / f"{language}.sha256").write_text(digest)
        self.revision = self.records["dotnet"]["revision"]
        self.enterContext(patch("builtins.print"))
        self.exchange = self.enterContext(patch.object(pairs, "exchange", return_value=None))

    def test_complete_matrix(self):
        pairs.run(self.archives, self.revision, self.output)
        self.assertCountEqual([call.args for call in self.exchange.call_args_list], MATRIX)
        report = json.loads(self.output.read_text())
        pairs.validate(report, self.revision, self.records)
        rows = report["results"]
        self.assertCountEqual([(r["profile"], r["client"], r["server"]) for r in rows], MATRIX)
        self.assertTrue(all(r["status"] == "passed" for r in rows))

        for change, altered in [
            ("missing", rows[1:]),
            ("duplicate", [rows[1], *rows[1:]]),
            ("skipped", [dict(rows[0], status="skipped"), *rows[1:]]),
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                pairs.validate(dict(report, results=altered), self.revision, self.records)
        with self.assertRaises(ValueError):
            pairs.validate(report, "b" * 40, self.records)

    def test_changed_program_fails_after_last_exchange(self):
        def change(profile, client, server):
            if (profile, client, server) == MATRIX[-1]:
                Path("examples/blood/hello").write_bytes(b"changed")

        self.exchange.side_effect = change
        with self.assertRaisesRegex(ValueError, "blood files differ"):
            pairs.run(self.archives, self.revision, self.output)
        self.assertFalse(json.loads(self.output.read_text())["passed"])

    def test_first_failure_stops_the_run(self):
        self.exchange.side_effect = AssertionError("wrong reply")
        with self.assertRaises(AssertionError):
            pairs.run(self.archives, self.revision, self.output)
        self.exchange.assert_called_once()
        report = json.loads(self.output.read_text())
        self.assertEqual([row["status"] for row in report["results"]], ["failed"] + ["skipped"] * 17)
        with self.assertRaises(ValueError):
            pairs.validate(report, self.revision, self.records)

    def test_bad_digest_prevents_every_exchange(self):
        (self.archives / "rattle.sha256").write_text("0" * 64)
        with self.assertRaises(ValueError):
            pairs.run(self.archives, self.revision, self.output)
        self.exchange.assert_not_called()
