"""Check the writer proof's archive inputs without running Lean or the SDK."""
from hashlib import sha256
from pathlib import Path
import subprocess
from unittest import TestCase
from unittest.mock import patch

from . import check, test_download, writer


LIBRARY = Path("tests/library/csharp/bin/Release/net11.0/Http11.dll")


class Writer(TestCase):
    package = test_download.Downloads.package
    archive = test_download.Downloads.archive

    def pair(self, language):
        roots, kept, record = test_download.Downloads.pair(self, language)
        # Use a real candidate commit so download reads the conformance kit from Git.
        revision = subprocess.check_output(["git", "log", "-1", "--format=%H", "--", "conformance"],
                                           cwd=check.ROOT, text=True).strip()
        for root in roots:
            for dll in root.rglob("*.dll"):
                dll.write_text(dll.name + revision)
        record.update(revision=revision, files=check.outputs(roots[0], language, revision))
        return roots, kept, record

    def setUp(self):
        self.kept, self.record = self.package("dotnet")
        self.revision = self.record["revision"]
        self.archives = self.kept.parent
        self.prove = self.enterContext(patch.object(writer, "prove"))

    def pack(self):
        path, digest = self.archive(self.kept)
        path.rename(self.archives / "dotnet.zip")
        (self.archives / "dotnet.sha256").write_text(digest + "\n")
        return digest

    def test_proof_sees_first_tested_library_and_report(self):
        digest = self.pack()

        def inspect(root, record):
            self.assertEqual(record, self.record)
            library = check.dotnet.tested_library(root, record)
            self.assertEqual(library, root / LIBRARY)
            self.assertEqual(library.read_bytes(), (self.kept / LIBRARY).read_bytes())
            # The two reports are equivalent but have different encodings.
            self.assertEqual((root / "server-report.json").read_bytes(),
                             (self.kept / "server-report.json").read_bytes())

        self.prove.side_effect = inspect
        result = writer.run(self.archives, self.revision)
        self.prove.assert_called_once()
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=check.ROOT, text=True).strip()
        self.assertEqual(result, dict(revision=self.revision, harness=head, archive=digest,
                                      library=sha256((self.kept / LIBRARY).read_bytes()).hexdigest(),
                                      passed=["EOFIL", "HeadEOF", "WriterIL"]))

    def test_wrong_revision_or_digest(self):
        self.pack()
        with self.assertRaisesRegex(ValueError, "revision"):
            writer.run(self.archives, "b" * 40)
        (self.archives / "dotnet.sha256").write_text("0" * 64)
        with self.assertRaisesRegex(ValueError, "digest"):
            writer.run(self.archives, self.revision)
        self.prove.assert_not_called()

    def test_second_build_changed_despite_new_checksums(self):
        name = Path("longer-right") / LIBRARY
        target = self.kept / name
        target.write_bytes(target.read_bytes() + b"changed")
        sums = self.kept / "SHA256SUMS"
        original = self.record["files"]["Http11.dll"]
        changed = sha256(target.read_bytes()).hexdigest()
        sums.write_text(sums.read_text().replace(f"{original}  {name}", f"{changed}  {name}"))
        self.pack()
        with self.assertRaisesRegex(ValueError, "different Http11.dll"):
            writer.run(self.archives, self.revision)
        self.prove.assert_not_called()

    def test_proof_failure_propagates(self):
        self.pack()
        self.prove.side_effect = subprocess.CalledProcessError(1, "proof")
        with self.assertRaises(subprocess.CalledProcessError):
            writer.run(self.archives, self.revision)
        self.prove.assert_called_once()
