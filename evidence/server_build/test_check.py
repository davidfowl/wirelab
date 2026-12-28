"""Controls for the comparison boundary. No toolchain or sockets needed."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import check


class BuildIdentity(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.roots = [Path(temp.name) / name for name in ("a", "b")]
        self.language = "rattle"
        self.inputs = {"conformance/suite.py": sha256(b"observer").hexdigest()}
        for root in self.roots:
            (root / "conformance").mkdir(parents=True)
            (root / "conformance/suite.py").write_bytes(b"observer")
            for language in check.BINARIES:
                for name in check.BINARIES[language]:
                    exe = root / name
                    exe.parent.mkdir(parents=True, exist_ok=True)
                    exe.write_text(name)
                    exe.chmod(0o700)
                    if language == "rattle":
                        exe.with_suffix(".verdict").write_text(name)

    def run_pair(self, gate):
        with patch.object(check, "archive"), patch.object(check, "inputs", return_value=self.inputs), \
                patch.object(check, "gate", side_effect=gate):
            return check.compare(self.language, "a" * 40, self.roots)

    def test_both_roots_run(self):
        for self.language in check.BINARIES:
            seen = []
            result = self.run_pair(lambda root, _: seen.append(root))
            self.assertEqual(seen, self.roots)
            self.assertEqual(set(result["files"]), set(check.BINARIES[self.language]))

    def test_same_root(self):
        self.roots[1] = self.roots[0]
        with self.assertRaisesRegex(ValueError, "distinct roots"):
            self.run_pair(self.fail)

    def test_shared_output(self):
        path = "src/rattle/bazel-bin/hello"
        (self.roots[1] / path).unlink()
        (self.roots[1] / path).symlink_to(self.roots[0] / path)
        with self.assertRaisesRegex(ValueError, "same file"):
            self.run_pair(self.fail)

    def test_stale_observer(self):
        (self.roots[1] / "conformance/suite.py").write_bytes(b"older")
        with self.assertRaisesRegex(ValueError, "differs from Git"):
            self.run_pair(self.fail)

    def test_extra_observer(self):
        (self.roots[0] / "conformance/extra.py").touch()
        with self.assertRaisesRegex(ValueError, "extra conformance"):
            self.run_pair(self.fail)

    def test_different_builds(self):
        self.language = "blood"
        (self.roots[1] / "comparison/boundary/blood/store").write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "build outputs differ"):
            self.run_pair(self.fail)

    def test_verdict(self):
        exe = self.roots[1] / "src/rattle/bazel-bin/handler_checks"
        verdict = exe.with_suffix(".verdict")
        verdict.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "verdict"):
            self.run_pair(self.fail)
        verdict.unlink()
        with self.assertRaises(FileNotFoundError):
            self.run_pair(self.fail)
        verdict.hardlink_to(exe)
        with self.assertRaisesRegex(ValueError, "verdict"):
            self.run_pair(self.fail)

    def test_change_during_run(self):
        self.language = "blood"
        with self.assertRaisesRegex(ValueError, "during testing"):
            self.run_pair(lambda root, _: (root / "tests/library/blood/checks").write_bytes(b"new"))

    def test_change_while_waiting(self):
        self.language = "blood"
        with self.assertRaisesRegex(ValueError, "before testing"):
            self.run_pair(lambda *_: (self.roots[1] / "examples/blood/hello").write_bytes(b"new"))

    def test_different_coverage(self):
        with self.assertRaisesRegex(ValueError, "different server coverage"):
            self.run_pair([{"schedules": 1}, {"schedules": 2}])
