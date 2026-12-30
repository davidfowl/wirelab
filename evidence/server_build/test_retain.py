"""Check the release upload layout with synthetic outputs and offline server reports."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from evidence.dotnet_build.test_check import make_outputs
from . import check, coverage, test_coverage


class RetainedBuilds(TestCase):
    def pair(self, language):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        roots = [base / "left", base / "longer-right"]
        revision = "a" * 40
        name = check.NAMES[language]
        report = test_coverage.report(name)
        for index, root in enumerate(roots):
            root.mkdir()
            (root / "conformance").symlink_to(test_coverage.KIT)
            # Distinct encodings catch copying the first report twice.
            (root / "server-report.json").write_text(json.dumps(report, indent=index))
            (root / "build.log").write_text("outside the upload")
            if language == "dotnet":
                make_outputs(root)
                for dll in root.rglob("*.dll"):
                    dll.write_text(dll.name + revision)
            else:
                for path in check.BINARIES[language]:
                    exe = root / path
                    exe.parent.mkdir(parents=True, exist_ok=True)
                    exe.write_text(path)
                    exe.chmod(0o700)
                    if language == "rattle":
                        exe.with_suffix(".verdict").write_text(path)
        if language == "dotnet":
            files = check.dotnet.hashes(check.dotnet.artifacts(roots[0]))
        else:
            files = {p: sha256(p.encode()).hexdigest() for p in check.BINARIES[language]}
        record = dict(revision=revision, language=language, roots=2, files=files,
                      serverChecks=coverage.validate(roots[0], report, name))
        return roots, base / "kept", record

    def test_both_builds_and_reports(self):
        for language, count in (("dotnet", 21), ("blood", 3), ("rattle", 6)):
            with self.subTest(language=language):
                roots, kept, record = self.pair(language)
                check.retain(language, roots, kept, record)
                expected = {}
                for root, prefix in zip(roots, (Path("."), Path("longer-right"))):
                    for file in root.rglob("*"):
                        if file.is_file() and file.name != "build.log":
                            expected[prefix / file.relative_to(root)] = sha256(file.read_bytes()).hexdigest()
                self.assertEqual(len(expected), 2 * (count + 1))
                actual = {p.relative_to(kept): sha256(p.read_bytes()).hexdigest()
                          for p in kept.rglob("*") if p.is_file() and p.name != "SHA256SUMS"}
                self.assertEqual(actual, expected)
                lines = (kept / "SHA256SUMS").read_text().splitlines()
                self.assertCountEqual(lines, [f"{digest}  {path}" for path, digest in expected.items()])

    def test_reject_changes_after_comparison(self):
        for language, path, change in [
            ("dotnet", "src/csharp/Http11/bin/Release/net11.0/Http11.deps.json", None),
            ("dotnet", "examples/csharp/bin/Release/net11.0/Http11.dll", "changed copy"),
            ("blood", "tests/library/blood/checks", "other binary"),
            ("rattle", "src/rattle/bazel-bin/hello.verdict", "different verdict"),
            ("blood", "server-report.json", json.dumps(test_coverage.report("Native Rattle"))),
        ]:
            with self.subTest(path=path):
                roots, kept, record = self.pair(language)
                changed = roots[1] / path
                if change is None:
                    changed.unlink()
                else:
                    changed.write_text(change)
                with self.assertRaises((ValueError, OSError)):
                    check.retain(language, roots, kept, record)
