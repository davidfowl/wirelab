"""Exercise the download checks on the same two-root layout the workflow retains."""
from hashlib import sha256
import json
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from . import check, coverage, download, test_coverage, test_retain


class Downloads(TestCase):
    pair = test_retain.RetainedBuilds.pair

    def setUp(self):
        kit = {name: (test_coverage.KIT / name).read_bytes()
               for name in [*coverage.INPUTS.values(), "upgrade_fields.py"]}
        self.enterContext(patch.object(download, "kit_inputs", return_value=kit))

    def package(self, language):
        roots, kept, record = self.pair(language)
        check.retain(language, roots, kept, record)
        (kept / f"{language}.json").write_text(json.dumps(record))
        (kept / "packages.txt").write_text("example-package\t1.0\n")
        return kept, record

    def archive(self, kept):
        path = kept.with_suffix(".zip")
        with ZipFile(path, "w") as archive:
            for file in kept.rglob("*"):
                if file.is_file():
                    archive.write(file, file.relative_to(kept))
        return path, sha256(path.read_bytes()).hexdigest()

    def test_both_roots(self):
        for language in check.NAMES:
            with self.subTest(language=language):
                kept, record = self.package(language)
                path, digest = self.archive(kept)
                self.assertEqual(download.verify(path, language, record["revision"], digest), record)

    def test_expected_download(self):
        kept, record = self.package("blood")
        path, digest = self.archive(kept)
        with self.assertRaises(ValueError):
            download.verify(path, "blood", record["revision"], "0" * 64)
        with self.assertRaises(ValueError):
            download.verify(path, "blood", "b" * 40, digest)

    def test_checksum_inventory(self):
        kept, record = self.package("blood")
        sums = kept / "SHA256SUMS"
        lines = sums.read_text().splitlines(keepends=True)
        for change, altered in [("missing", lines[1:]), ("duplicate", lines + lines[:1])]:
            with self.subTest(change=change):
                sums.write_text("".join(altered))
                path, digest = self.archive(kept)
                with self.assertRaises(ValueError):
                    download.verify(path, "blood", record["revision"], digest)

    def test_recomputed_checksums_do_not_replace_the_build_record_or_kit(self):
        for language, name, replacement in [
            ("blood", "examples/blood/hello", b"other build"),
            ("rattle", "src/rattle/bazel-bin/hello.verdict", None),
            ("dotnet", "server-report.json", json.dumps(test_coverage.report("Blood")).encode()),
        ]:
            with self.subTest(language=language, name=name):
                kept, record = self.package(language)
                target = kept / "longer-right" / name
                if replacement is None:
                    target.unlink()
                else:
                    target.write_bytes(replacement)
                sums = kept / "SHA256SUMS"
                paths = [line.split("  ")[1] for line in sums.read_text().splitlines()]
                sums.write_text("".join(f"{sha256((kept / p).read_bytes()).hexdigest()}  {p}\n"
                                        for p in paths if (kept / p).exists()))
                path, digest = self.archive(kept)
                with self.assertRaises(ValueError):
                    download.verify(path, language, record["revision"], digest)
