"""Offline CI contract checks. No sockets, builds or timed workloads."""
import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import nightly


class Nightly(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "periods.csv"

    def samples(self, name):
        with (Path(__file__).parent / "results.csv").open() as stream:
            return [{k: v if k == "server" else float(v) for k, v in row.items()}
                    for row in csv.DictReader(stream) if row["server"] == name]

    def test_independent_verdicts(self):
        for name, missed in (("C#", []), ("Blood", ["simulated miss"])):
            rows = self.samples(name)

            def replay(server, periods, seconds, record):
                self.assertEqual((server, periods, seconds), (name, 20, 30))
                for row in rows:
                    record(row)
                return rows, missed

            with patch.object(nightly, "soak", replay):
                path = self.path.with_name(name + ".csv")
                self.assertEqual(nightly.run(name, path), int(bool(missed)))
                self.assertEqual(len(path.read_text().splitlines()), 21)
                self.assertNotIn("simulated miss", path.read_text())

    def test_partial_capture_fails_and_preserves_first_period(self):
        def interrupt(server, periods, seconds, record):
            record(self.samples(server)[0])
            raise TimeoutError

        with patch.object(nightly, "soak", interrupt), self.assertRaises(TimeoutError):
            nightly.run("Blood", self.path)
        self.assertEqual(len(self.path.read_text().splitlines()), 2)

    def test_incomplete_success_is_an_error(self):
        with patch.object(nightly, "soak", return_value=([], [])), self.assertRaises(ValueError):
            nightly.run("C#", self.path)

    def test_bad_sample(self):
        def invalid(server, periods, seconds, record):
            record(dict(self.samples(server)[0], served="invalid"))

        with patch.object(nightly, "soak", invalid), self.assertRaises(ValueError):
            nightly.run("Blood", self.path)
        self.assertNotIn("invalid", self.path.read_text())

    def test_wrong_lane_or_period(self):
        for index, change in enumerate((dict(server="C#"), dict(period=2), dict(p99_ms=float("nan")))):
            def invalid(server, periods, seconds, record):
                record(dict(self.samples(server)[0], **change))

            with self.subTest(change=change), patch.object(nightly, "soak", invalid):
                with self.assertRaises(ValueError):
                    nightly.run("Blood", self.path.with_name(f"{index}.csv"))

    def test_duplicate(self):
        def duplicate(server, periods, seconds, record):
            first = self.samples(server)[0]
            record(first)
            record(first)

        with patch.object(nightly, "soak", duplicate), self.assertRaises(ValueError):
            nightly.run("Blood", self.path)
        self.assertEqual(len(self.path.read_text().splitlines()), 2)
