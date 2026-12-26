import tempfile
import unittest
from pathlib import Path

from .representations import prepare, verify


class RepresentationTests(unittest.TestCase):
    def test_proved_pair_uses_original_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            build = project / "BUILD.bazel"
            original = 'rattle_library(name = "http11", proved = True)\n'
            build.write_text(original)
            source = project / "checks/representations.rs"
            source.parent.mkdir()
            source.write_text("#[test]\nfn example() {}\n")
            prepare(project)
            text = build.read_text()
            self.assertIn(original, text)
            self.assertIn('root = "checks/representations.rs"', text)
            self.assertIn('deps = ["@rattle//library/std", ":http11"]', text)
            self.assertIn('crate = ":representation_checks"', text)
            self.assertEqual(text.count("proved = True"), 3)
            self.assertEqual(source.read_text(), "#[test]\nfn example() {}\n")

    def test_require_matching_verdicts_and_complete_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "bazel-bin").mkdir()
            for suffix, content in (("harness", b"plain"), ("io_harness", b"")):
                binary = project / "bazel-bin" / f"representation_test_{suffix}"
                binary.write_bytes(content)
                binary.with_suffix(".verdict").write_bytes(content)
            log = project / "bazel-testlogs/representation_test/test.log"
            log.parent.mkdir(parents=True)
            log.write_text("20 passed, 0 failed\n")
            verify(project, 20)
            with self.assertRaises(ValueError):
                verify(project, 22)
            binary.write_bytes(b"changed")
            with self.assertRaises(ValueError):
                verify(project, 20)
