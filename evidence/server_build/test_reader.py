"""Exercise the reader proof boundary offline with the paired kit fixture."""
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from . import reader, test_writer


class Reader(TestCase):
    package = test_writer.Writer.package
    archive = test_writer.Writer.archive
    pair = test_writer.Writer.pair
    pack = test_writer.Writer.pack

    def setUp(self):
        self.kept, self.record = self.package("dotnet")
        self.revision = self.record["revision"]
        self.archives = self.kept.parent
        self.digest = self.pack()
        self.prove = self.enterContext(patch.object(reader, "prove"))

    def test_tested_dll_and_receipt(self):
        def inspect(dll, work):
            self.assertEqual(dll.read_bytes(), (self.kept / test_writer.LIBRARY).read_bytes())
            self.assertFalse(any(work.iterdir()))
            return ["proof report"]
        self.prove.side_effect = inspect
        result = reader.run(self.archives, self.revision)
        self.prove.assert_called_once()
        self.assertEqual(result["archive"], self.digest)
        self.assertEqual(result["library"], sha256((self.kept / test_writer.LIBRARY).read_bytes()).hexdigest())
        self.assertEqual(result["axioms"], ["proof report"])

    def test_different_download_stops_before_lean(self):
        (self.archives / "dotnet.sha256").write_text("0" * 64)
        with self.assertRaisesRegex(ValueError, "digest"):
            reader.run(self.archives, self.revision)
        self.prove.assert_not_called()

    def test_changed_after_proof(self):
        self.prove.side_effect = lambda dll, work: dll.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "kit differs|different Http11.dll"):
            reader.run(self.archives, self.revision)

    def test_reports_require_all_expected_theorems(self):
        ok = "'Observed.selectorCorrect' depends on axioms: [propext]"
        for lines in ([], [ok, ok], [ok.replace("propext", "sorryAx")], [ok.replace("Correct", "Other")]):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                reader.reports(lines, "Observed", ("selectorCorrect",))
