import tempfile
import unittest
from pathlib import Path

from .representations import SERVERS, prepare, verify, verify_servers


class RepresentationTests(unittest.TestCase):
    def test_every_server_requires_a_nonempty_matching_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            (project / "bazel-bin").mkdir()
            for name in SERVERS:
                binary = project / "bazel-bin" / name
                binary.write_bytes(name.encode())
                binary.with_suffix(".verdict").write_bytes(name.encode())
            verify_servers(project)
            for name in SERVERS:
                binary = project / "bazel-bin" / name
                binary.write_bytes(b"changed!")
                with self.assertRaisesRegex(ValueError, name):
                    verify_servers(project)
                binary.write_bytes(b"")
                binary.with_suffix(".verdict").write_bytes(b"")
                with self.assertRaisesRegex(ValueError, name):
                    verify_servers(project)
                binary.write_bytes(name.encode())
                binary.with_suffix(".verdict").write_bytes(name.encode())

    def test_proved_pair_adapts_only_pipeline_transfer(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp)
            build = project / "BUILD.bazel"
            original = 'rattle_library(name = "http11", proved = True)\n'
            build.write_text(original)
            source = project / "checks/representations.rs"
            source.parent.mkdir()
            original_test = "client.pipeline(&batch, |response| { bodies.push(response.body); Ok(()) }).unwrap();"
            for invalid in ("", original_test * 2):
                source.write_text(invalid)
                with self.assertRaisesRegex(ValueError, "one pipeline body transfer"):
                    prepare(project)
                self.assertEqual(build.read_text(), original)
                self.assertEqual(source.read_text(), invalid)
            source.write_text(original_test)
            prepare(project)
            text = build.read_text()
            self.assertIn(original, text)
            self.assertIn('root = "checks/representations.rs"', text)
            self.assertIn('deps = ["@rattle//library/std", ":http11"]', text)
            self.assertIn('crate = ":representation_checks"', text)
            self.assertEqual(text.count("proved = True"), 3)
            self.assertEqual(source.read_text(),
                             "client.pipeline(&batch, |mut response| { "
                             "bodies.push(std::mem::take(&mut response.body)); Ok(()) }).unwrap();")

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
