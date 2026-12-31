"""Exercise the reader proof boundary offline with the paired kit fixture."""
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from tests.library import chunk_metadata, cve_public, deadlines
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

    def public_check(self):
        self.enterContext(patch.object(reader.socket, "if_nameindex", return_value=[(1, "lo")]))
        self.enterContext(patch.object(reader, "_runtime", return_value="11.0.1"))
        def metadata(name, command):
            self.assertEqual(name, "csharp")
            self.assertEqual(sha256(Path(command[1]).read_bytes()).hexdigest(), self.record["files"]["Checks.dll"])
            print("csharp passed buffered and streaming chunk metadata at limit - 1, limit and limit + 1")

        self.enterContext(patch.object(chunk_metadata, "check", side_effect=metadata))
        self.enterContext(patch.object(deadlines, "check", side_effect=lambda name: print(
            "csharp idle after a reply 10 s, fresh connection served")))
        return self.enterContext(patch.object(cve_public, "check"))

    def test_public_uses_both_archived_examples(self):
        seen = []
        def inspect(name):
            seen.append(Path.cwd())
            self.assertEqual(name, "csharp")
            dll = Path(cve_public.EXAMPLES[name][0][1])
            self.assertEqual(sha256(dll.read_bytes()).hexdigest(), self.record["files"]["Example.dll"])
            print(reader.PUBLIC)
        self.public_check().side_effect = inspect
        result = reader.public(self.archives, self.revision)
        self.assertEqual(seen, [seen[0], seen[0] / "longer-right"])
        for key in ("left", "longer-right"):
            self.assertEqual(result["roots"][key]["cases"], reader.PUBLIC)
        self.assertEqual(result["example"], self.record["files"]["Example.dll"])
        self.prove.assert_not_called()

    def test_public_rejects_another_network_or_command(self):
        case = self.public_check()
        with patch.object(reader.socket, "if_nameindex", return_value=[(1, "lo"), (2, "eth0")]), \
                self.assertRaisesRegex(ValueError, "loopback"):
            reader.public(self.archives, self.revision)
        with patch.dict(cve_public.EXAMPLES, csharp=(["dotnet", "other.dll"], 18096)), \
                self.assertRaisesRegex(ValueError, "command"):
            reader.public(self.archives, self.revision)
        case.assert_not_called()

    def test_public_requires_summary_and_rechecks_example(self):
        case = self.public_check()
        case.side_effect = lambda name: print("csharp summary")
        with self.assertRaisesRegex(ValueError, "summary"):
            reader.public(self.archives, self.revision)
        case.side_effect = lambda name: Path(cve_public.EXAMPLES[name][0][1]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "kit differs"):
            reader.public(self.archives, self.revision)
