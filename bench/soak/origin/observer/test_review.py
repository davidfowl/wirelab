"""Exercise the restore path with synthetic receipts. Never download or change trial data."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from . import review


class Restore(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.files = {
            "receipt": f"verify {review.STRICT[1]} {review.run.RC10} 1".encode(),
            "exit.txt": b"1",
            "verify.log": b"ThreadSanitizer: unexpected memory mapping\nFAIL thread\n",
            "guest.log": b"private test data",
        }

    def package(self):
        buffer = BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            for name, contents in self.files.items():
                member = tarfile.TarInfo("./" + name)
                member.size = len(contents)
                archive.addfile(member, BytesIO(contents))
        path = self.folder / "1.zip"
        with ZipFile(path, "w") as archive:
            archive.writestr("results.tgz", buffer.getvalue())
        return sha256(path.read_bytes()).hexdigest(), sha256(buffer.getvalue()).hexdigest()

    def check(self):
        expected = (1, review.STRICT[1], 1, *self.package())
        output = StringIO()
        with patch.object(review, "STRICT", expected), redirect_stdout(output):
            review.strict_failure(self.folder)
        return output.getvalue()

    def test_prebuild_failure_preserved_without_logs(self):
        self.assertEqual(self.check(), "Artifact 1, recorded exit 1: TSan startup failed before the strict DLL\n")

    def test_both_digests_are_mandatory(self):
        outer, inner = self.package()
        for pair in ((outer, "0" * 64), ("0" * 64, inner)):
            with self.assertRaisesRegex(ValueError, "digest"):
                review.bundle_bytes(self.folder, 1, *pair)

    def test_different_revision_exit_or_stage(self):
        original = self.files
        for key, value in (("receipt", original["receipt"].replace(review.run.RC10.encode(), b"0" * 40)),
                           ("exit.txt", b"0"), ("verify.log", b"FAIL thread"),
                           ("Http11.dll", b"later build"), ("strict.sha256", b"later digest")):
            self.files = original | {key: value}
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
