"""Check offline review of three synthetic archives with the real generated scripts."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from . import strict

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = "a" * 40
COMPILER = "b" * 64


class StrictArchives(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        cls.scripts = {}
        for i in (1, 2, 3):
            script = subprocess.check_output(
                [sys.executable, "-B", "-m", "scripts.ci.verify_part", f"{i}/3"], cwd=ROOT)
            cls.scripts[i] = sha256(script).hexdigest()

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.machine = f"{self.revision}\nLinux\nrustc 1.100.1\n{COMPILER}  ../.tools/rattle/rattle/build/rattle\n"
        self.digests = [self.write(i) for i in (1, 2, 3)]

    def receipt(self, i):
        return (f"run=123\nattempt=2\nworkflow={WORKFLOW}\npart={i}/3\n"
                f"keep_going=false\nscript_sha256={self.scripts[i]}\nexit=0\n")

    def write(self, i, *, machine=None, receipt=None, log="finished\n"):
        path = self.folder / f"verify-{i}-2.zip"
        with ZipFile(path, "w") as archive:
            archive.writestr("machine.txt", self.machine if machine is None else machine)
            archive.writestr("part.txt", self.receipt(i) if receipt is None else receipt)
            if log is not None:
                archive.writestr("verify.log", log)
        return sha256(path.read_bytes()).hexdigest()

    def verify(self):
        return strict.verify(self.folder, self.revision, WORKFLOW, 123, 2, self.digests)

    def test_all_three_parts(self):
        rows = self.verify()
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(isinstance(row, dict) for row in rows))

    def test_wrong_or_missing_download(self):
        for digests in (self.digests[:2], self.digests[::-1], [*self.digests[:2], "0" * 64]):
            with self.subTest(digests=digests), self.assertRaises(ValueError):
                strict.verify(self.folder, self.revision, WORKFLOW, 123, 2, digests)
        (self.folder / "verify-3-2.zip").unlink()
        with self.assertRaises((ValueError, OSError)):
            self.verify()

    def test_matching_zip_digest_cannot_replace_a_strict_part(self):
        for before, after in (
            ("run=123", "run=124"), ("attempt=2", "attempt=1"), (WORKFLOW, "c" * 40),
            ("part=2/3", "part=1/3"), ("keep_going=false", "keep_going=true"),
            (self.scripts[2], self.scripts[1]), ("exit=0", "exit=127"), ("exit=0\n", ""),
        ):
            with self.subTest(change=before):
                self.digests[1] = self.write(2, receipt=self.receipt(2).replace(before, after))
                with self.assertRaises(ValueError):
                    self.verify()

    def test_checkout_compiler_and_log(self):
        for change in (dict(machine=self.machine.replace(self.revision, WORKFLOW)),
                       dict(machine=self.machine.replace(COMPILER, "c" * 64)),
                       dict(log=None), dict(log="")):
            with self.subTest(change=change):
                self.digests[2] = self.write(3, **change)
                with self.assertRaises(ValueError):
                    self.verify()
