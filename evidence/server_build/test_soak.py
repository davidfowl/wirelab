"""Check the load applications against paired kit records without running a build."""
from hashlib import sha256
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from . import soak, test_retain

DOTNET = Path("bench/soak/csharp/bin/Release/net11.0")
BLOOD = Path("bench/soak/blood/soak")
RATTLE = Path("src/rattle/bazel-bin/soak")
VERDICT = RATTLE.with_suffix(".verdict")


class Soak(TestCase):
    def pair(self, language):
        roots, kept, record = test_retain.RetainedBuilds.pair(self, language)
        if language == "dotnet":
            checks = roots[0] / "tests/library/csharp/bin/Release/net11.0"
            data = {DOTNET / name: (checks / name).read_bytes() for name in ("Http11.dll", "Http11.pdb")}
            data.update({DOTNET / "Probe.dll": b"Probe" + record["revision"].encode(),
                         DOTNET / "Probe.pdb": b"symbols", DOTNET / "Probe.deps.json": b"{}",
                         DOTNET / "Probe.runtimeconfig.json": b"{}"})
        else:
            data = {BLOOD: b"blood"} if language == "blood" else {RATTLE: b"rattle", VERDICT: b"rattle"}
        for root in roots:
            for name, content in data.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
                if name in (BLOOD, RATTLE):
                    path.chmod(0o700)
        return roots, kept, record, {str(k): sha256(v).hexdigest() for k, v in data.items()}

    def test_both_copies_of_each_application(self):
        for language in ("dotnet", "blood", "rattle"):
            with self.subTest(language=language):
                roots, kept, record, expected = self.pair(language)
                self.assertEqual(soak.files(roots[0], record), expected)
                self.assertEqual(soak.stage(roots, record, kept), expected)
                for target in (kept, kept / "longer-right"):
                    self.assertEqual(soak.files(target, record), expected)
                for name in expected:
                    self.assertFalse((kept / name).samefile(kept / "longer-right" / name))

    def test_exact_dotnet_outputs(self):
        roots, _, record, _ = self.pair("dotnet")
        folder = roots[0] / DOTNET
        extra = folder / "extra.dll"
        extra.write_bytes(b"extra")
        with self.assertRaises(ValueError):
            soak.files(roots[0], record)
        extra.unlink()
        (folder / "Probe.runtimeconfig.json").unlink()
        with self.assertRaises(ValueError):
            soak.files(roots[0], record)

    def test_checked_library_and_symbols(self):
        for name in ("Http11.dll", "Http11.pdb"):
            with self.subTest(name=name):
                roots, _, record, _ = self.pair("dotnet")
                record["files"][name] = "0" * 64
                with self.assertRaises(ValueError):
                    soak.files(roots[0], record)

    def test_revision_in_both_assemblies_even_with_matching_hash(self):
        for name in ("Probe.dll", "Http11.dll"):
            with self.subTest(name=name):
                roots, _, record, _ = self.pair("dotnet")
                (roots[0] / DOTNET / name).write_bytes(b"stale")
                if name == "Http11.dll":
                    record["files"][name] = sha256(b"stale").hexdigest()
                with self.assertRaises(ValueError):
                    soak.files(roots[0], record)

    def test_native_executables(self):
        for language, name in (("blood", BLOOD), ("rattle", RATTLE)):
            roots, _, record, _ = self.pair(language)
            path = roots[0] / name
            path.chmod(0o600)
            with self.subTest(language=language, change="mode"), self.assertRaises(ValueError):
                soak.files(roots[0], record)
            path.chmod(0o700)
            path.write_bytes(b"")
            if language == "rattle":
                (roots[0] / VERDICT).write_bytes(b"")
            with self.subTest(language=language, change="empty"), self.assertRaises(ValueError):
                soak.files(roots[0], record)

    def test_distinct_matching_verdict(self):
        roots, _, record, _ = self.pair("rattle")
        verdict = roots[0] / VERDICT
        verdict.write_bytes(b"other")
        with self.assertRaises(ValueError):
            soak.files(roots[0], record)
        verdict.unlink()
        verdict.hardlink_to(roots[0] / RATTLE)
        with self.assertRaises(ValueError):
            soak.files(roots[0], record)

    def test_second_root_must_be_equal_and_independent(self):
        for change in ("different bytes", "same file"):
            with self.subTest(change=change):
                roots, kept, record, _ = self.pair("blood")
                other = roots[1] / BLOOD
                if change == "same file":
                    other.unlink()
                    other.hardlink_to(roots[0] / BLOOD)
                else:
                    other.write_bytes(b"different")
                with self.assertRaises(ValueError):
                    soak.stage(roots, record, kept)

    def test_failure_on_the_second_app_preserves_the_first_result(self):
        roots, destination, record, expected = self.pair("blood")
        kit = destination.parent / "blood.json"
        kit.write_text(json.dumps(record))
        with (patch.object(soak.subprocess, "check_output", return_value="b" * 40),
              patch.object(soak.check, "archive", return_value=b""),
              patch.object(soak.check, "inputs", return_value={}),
              patch.object(soak.check, "inspect", return_value=record["files"]),
              patch.object(soak, "compile_app", return_value={}),
              patch.object(soak, "exercise", side_effect=[None, TimeoutError]) as exercise,
              self.assertRaises(TimeoutError)):
            soak.qualify(destination.parent, kit, "blood", record["revision"], destination)
        self.assertEqual(exercise.call_args.args, (destination / "apps/longer-right", "blood"))
        result = json.loads((destination / "soak.json").read_text())
        self.assertEqual(result["kit_sha256"], sha256(kit.read_bytes()).hexdigest())
        self.assertEqual(result["files"], expected)
        self.assertEqual(result["passed"], ["left"])
        self.assertEqual(result["failure"], "TimeoutError")

    def test_verify_a_download_against_the_chosen_kit(self):
        for language in ("blood", "rattle", "dotnet"):
            with self.subTest(language=language):
                roots, destination, record, _ = self.pair(language)
                base = destination.parent
                kit = base / "record.json"
                kit.write_text(json.dumps(record))
                harness = "b" * 40
                with (patch.object(soak.subprocess, "check_output", return_value=harness),
                      patch.object(soak.check, "archive", return_value=b""),
                      patch.object(soak.check, "inputs", return_value={}),
                      patch.object(soak.check, "inspect", return_value=record["files"]),
                      patch.object(soak, "compile_app", return_value={}),
                      patch.object(soak, "exercise")):
                    soak.qualify(base, kit, language, record["revision"], destination)
                path = base / "load.zip"

                def save():
                    with ZipFile(path, "w") as archive:
                        for file in destination.rglob("*"):
                            if file.is_file():
                                archive.write(file, file.relative_to(destination))
                    return sha256(path.read_bytes()).hexdigest()

                def verify(digest, commit=harness):
                    return soak.verify(path, digest, kit, language, record["revision"], commit)

                digest = save()
                self.assertEqual(verify(digest)["passed"], ["left", "longer-right"])
                with self.assertRaises(ValueError):
                    verify("0" * 64)
                with self.assertRaises(ValueError):
                    verify(digest, "c" * 40)
                kit.write_text(json.dumps(record, indent=2))
                with self.assertRaises(ValueError):
                    verify(digest)
                kit.write_text(json.dumps(record))
                program = destination / "apps/longer-right" / soak.PROGRAM[language]
                program.write_bytes(program.read_bytes() + b"changed")
                with self.assertRaises(ValueError):
                    verify(save())
