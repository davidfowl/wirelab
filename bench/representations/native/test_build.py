"""Exercise trial assembly and publication without a compiler or listening socket."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bench.representations.fragments.build import routes
from bench.representations.specialize.build import prepare as specialize
from . import build


class BuildTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.output = self.work / "out"

    def test_native_matrix(self):
        # Compare the Rattle consumer byte for byte with each original generator.
        for tree in ("examples/csharp", "examples/blood", "src/rattle/examples"):
            (self.work / tree).mkdir(parents=True)
        specialize(self.work, True)
        consumer = "src/rattle/examples/hello.rs"
        ordinary = (self.work / consumer).read_bytes()
        routes(self.work)
        fixed = (self.work / consumer).read_bytes()

        def fake(root, dest, trial, native, *, prepare):
            self.assertTrue(native)
            study = dest.parent.name
            self.assertEqual(trial, dest.name == "after")
            with TemporaryDirectory() as temp:
                work = Path(temp)
                shutil.copytree(root / "src/rattle/src", work / "src/rattle/src")
                prepare(work, trial)
                self.assertEqual((work / consumer).read_bytes(), fixed if study == "fragments" else ordinary)
            binary = dest / "native"
            binary.write_text(f"{study}/{dest.name}")
            binary.chmod(0o700)

        with patch.object(build.paths, "build", side_effect=fake) as compiler:
            build.build(self.output)
        self.assertEqual(compiler.call_count, 6)
        for study in ("storage", "classification", "lifetime", "fragments"):
            for version in ("before", "after"):
                source = "storage" if version == "before" and study != "fragments" else study
                binary = self.output / study / version / "native"
                self.assertEqual(binary.read_text(), f"{source}/{version}")

    def test_silent_patch_skip(self):
        shutil.copytree(build.ROOT / "src/rattle/src", self.work / "src/rattle/src")
        with patch.object(build, "apply_patch") as apply, self.assertRaisesRegex(ValueError, "unexpected storage"):
            build.configure(self.work, True, study="storage")
        apply.assert_called_once()

    def test_historical_baseline(self):
        src = self.work / "src/rattle/src"
        src.mkdir(parents=True)
        (src.parent / "BUILD.bazel").write_text("changed exclusions")
        (src.parent / "future").mkdir()
        (src.parent / "future/BUILD.bazel").write_text("newer target")
        (src / "future.rs").write_text("newer module")
        (src / "message.rs").write_text("newer field reader")
        build.configure(self.work, False, study="storage")
        self.assertFalse((src / "future.rs").exists())
        self.assertNotIn("fn scan_line(", (src / "message.rs").read_text())
        self.assertTrue((src / "shutdown/linux.rs").is_file())
        self.assertFalse((src.parent / "future").exists())
        baseline = build.historical_sources()
        self.assertNotIn(b"changed exclusions", baseline["BUILD.bazel"])
        self.assertEqual({str(p.relative_to(src.parent)): p.read_bytes()
                          for p in src.parent.rglob("*") if p.is_file() and p.name != "hello.rs"},
                         {name: data for name, data in baseline.items() if name != "examples/hello.rs"})

    def test_scratch_only(self):
        with patch.object(build, "ROOT", self.work), self.assertRaisesRegex(ValueError, "disposable"):
            build.install_sources(self.work)
        elsewhere = self.work / "other"
        elsewhere.mkdir()
        (self.work / "src").symlink_to(elsewhere)
        with self.assertRaisesRegex(ValueError, "disposable"):
            build.install_sources(self.work)
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_tree_mismatch(self):
        with patch.object(build, "TREE", "unexpected"), self.assertRaisesRegex(ValueError, "source tree"):
            build.historical_sources.__wrapped__()

    def test_stale_output(self):
        self.output.mkdir()
        old = self.output / "native"
        old.write_text("stale")
        with patch.object(build.paths, "build") as compiler, self.assertRaises(FileExistsError):
            build.build(self.output)
        compiler.assert_not_called()
        self.assertEqual(old.read_text(), "stale")

    def test_missing_compat_output(self):
        with patch.object(build, "compile_rust"), patch.object(build.paths, "build") as native:
            with self.assertRaisesRegex(RuntimeError, "missing executable"):
                build.build(self.output, compat=True)
        native.assert_not_called()
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
