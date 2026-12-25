"""Challenge the saved observations without starting any listener."""
import json
from pathlib import Path
import unittest

from tests.server.admission.shared_refund.run import check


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
