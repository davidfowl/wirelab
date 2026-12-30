"""Challenge the saved observations without starting any listener."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.library import body_budget
from tests.server.admission.shared_refund import run
from tests.server.admission.shared_refund.run import check


class Capture(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.checks = root / "Checks.dll"
        self.library = root / "Http11.dll"
        self.handler = root / "handler_checks"
        self.verdict = self.handler.with_suffix(".verdict")
        self.checks.write_bytes(b"checks")
        self.library.write_bytes(b"library")
        self.handler.write_bytes(b"native")
        self.verdict.write_bytes(b"native")
        self.enterContext(patch.dict(run.ADAPTERS, {
            ".NET 11": ["dotnet", str(self.checks), "--body-budget"],
            "Native Rattle": [str(self.handler), "--body-budget"],
            "Blood": [str(self.checks), "--body-budget"],
        }))

    def test_port_count(self):
        for name, count in [(".NET 11", 7), ("Native Rattle", 7), ("Blood", 6)]:
            with self.subTest(name=name), patch.object(body_budget, "ports", side_effect=StopIteration) as ports:
                with self.assertRaises(StopIteration):
                    run.capture(name)
                ports.assert_called_once_with(count)

    def test_capture_identity(self):
        with patch.object(run, "schedule", side_effect=lambda cmd, stream, s, h: run.expected(s, h)):
            data = run.capture(".NET 11")
            self.assertEqual(data["sha256"], sha256(b"checks").hexdigest())
            self.assertEqual(data["library_sha256"], sha256(b"library").hexdigest())
            check(data, ".NET 11")
            for field in ("library_sha256", "sha256"):
                for invalid in (None, 0, "f" * 63, "z" * 64):
                    with self.assertRaisesRegex(ValueError, field):
                        check({**data, field: invalid}, ".NET 11")
            for name in ("Blood", "Native Rattle"):
                data = run.capture(name)
                self.assertEqual(set(data), {"adapter", "sha256", "runs"})
                check(data, name)

    def test_changes_during_measurement(self):
        for name, files in [(".NET 11", [self.checks]), (".NET 11", [self.library]),
                            ("Native Rattle", [self.verdict]), ("Native Rattle", [self.handler]),
                            ("Native Rattle", [self.handler, self.verdict])]:
            def change(*args):
                for path in files:
                    path.write_bytes(b"changed")
            original = [path.read_bytes() for path in files]
            with self.subTest(files=files), patch.object(run, "schedule", side_effect=change) as schedule:
                with self.assertRaises(ValueError):
                    run.capture(name)
                self.assertEqual(schedule.call_count, len(run.SCHEDULES))
            for path, contents in zip(files, original):
                path.write_bytes(contents)

    def test_verdict_must_be_separate_and_matching_before_start(self):
        with patch.object(run, "schedule") as schedule:
            self.verdict.write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "verdict"):
                run.capture("Native Rattle")
            self.verdict.unlink()
            self.verdict.hardlink_to(self.handler)
            with self.assertRaisesRegex(ValueError, "verdict"):
                run.capture("Native Rattle")
            schedule.assert_not_called()


class Replay(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(Path(__file__).with_name("blood.json").read_text())
        check(self.data, "Blood")

    def test_refund_amount(self):
        # At 2+2, a second refund and a full reset both report four.
        # At 1+3, the same errors produce two and four respectively.
        for row in self.data["runs"]:
            values = dict(row["events"])
            for amount in (0, 2 * row["stopped"], 4):
                with self.subTest(row=row["stopped"], amount=amount):
                    entry, = [e for e in row["events"] if e[0] == "after stop"]
                    entry[1] = amount
                    with self.assertRaisesRegex(ValueError, "after stop"):
                        check(self.data, "Blood")
                    entry[1] = values["after stop"]

    def test_correct_reports_cannot_hide_wrong_admission_or_release(self):
        events = self.data["runs"][0]["events"]
        for label, wrong in [("both held", 2), ("stopped EOF", False), ("fixed three", 100),
                             ("chunked", 100), ("contender grant", 503), ("full again", 2),
                             ("contender reply", 500), ("after contender EOF", 4),
                             ("survivor reply", 503), ("after survivor EOF", 6)]:
            with self.subTest(label=label):
                entry, = [e for e in events if e[0] == label]
                old, entry[1] = entry[1], wrong
                with self.assertRaisesRegex(ValueError, label):
                    check(self.data, "Blood")
                entry[1] = old

    def test_reordered(self):
        events = self.data["runs"][0]["events"]
        events[0], events[2] = events[2], events[0]
        with self.assertRaisesRegex(ValueError, "survivor grant"):
            check(self.data, "Blood")

    def test_incomplete(self):
        self.data["runs"][1]["events"].pop()
        with self.assertRaises(ValueError):
            check(self.data, "Blood")
        self.data["runs"].pop()
        with self.assertRaises(ValueError):
            check(self.data, "Blood")

    def test_identity(self):
        with self.assertRaises(ValueError):
            check(self.data, "Native Rattle")
        self.data["sha256"] = "not a hash"
        with self.assertRaises(ValueError):
            check(self.data, "Blood")

    def test_one_extra_byte(self):
        row = self.data["runs"][1]
        event, = [entry for entry in row["events"] if entry[0] == "fixed two"]
        event[1] = 100
        with self.assertRaisesRegex(ValueError, "fixed two"):
            check(self.data, "Blood")
