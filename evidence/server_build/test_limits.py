"""Check saved and synthetic admission measurements against the three RC4 build records."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tests.server.admission.qualification.aggregate import OWNERS, STAGES
from . import limits
from .limits import validate


ADAPTERS = {
    "dotnet": ("csharp", 128, ["Checks.dll", "Http11.dll"]),
    "blood": ("blood", 48, ["tests/library/blood/checks"]),
    "rattle": ("rattle", 48, ["src/rattle/bazel-bin/handler_checks"]),
}


def fixture(language):
    record = json.loads((Path(__file__).with_name("b0365fd0") / f"{language}.json").read_text())
    server, cap, paths = ADAPTERS[language]
    samples = [
        dict(stage=stage, free=free, queues=queues, accepted=owners,
             sockets=6 + peers - int(i > 1), fds=14, rss_kib=4096, peak_kib=4096,
             observed_peak_kib=4096, settling_kib=[])
        for i, ((stage, free, queues, peers), owners) in enumerate(zip(STAGES, OWNERS, strict=True))
    ]
    return record, dict(harness="b" * 40, language=language, revision=record["revision"], server=server,
                        hashes=[record["files"][path] for path in paths], passed=True,
                        fd_limit=512, rss_limit_mib=cap, samples=samples)


class Limits(TestCase):
    def test_saved_rc4(self):
        root = Path(__file__).with_name("b0365fd0")
        for language in ADAPTERS:
            with self.subTest(language=language):
                record = json.loads((root / f"{language}.json").read_text())
                result = json.loads((root / "limits" / f"{language}.json").read_text())
                self.assertEqual(result["harness"], "e39a19bbf8c61633f90c5dfbadb058813e58510b")
                validate(record, result)

    def test_each_archived_adapter(self):
        for language in ADAPTERS:
            with self.subTest(language=language):
                validate(*fixture(language))

    def test_wrong_identity_or_failed_run(self):
        record, result = fixture("rattle")
        for field, value in (("harness", ""), ("revision", "a" * 40), ("language", "blood"), ("server", "rattle-compat"),
                             ("hashes", ["0" * 64]), ("passed", False), ("passed", 1)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate(record, dict(result, **{field: value}))

    def test_single_build_is_not_a_pair(self):
        record, result = fixture("blood")
        with self.assertRaises(ValueError):
            validate(dict(record, roots=1), result)

    def test_dotnet_requires_the_measured_library(self):
        record, result = fixture("dotnet")
        adapter, library = result["hashes"]
        for hashes in ([adapter], [adapter, "0" * 64], [library, adapter]):
            with self.subTest(hashes=hashes), self.assertRaises(ValueError):
                validate(record, dict(result, hashes=hashes))

    def test_changed_caps_even_when_samples_fit(self):
        record, result = fixture("blood")
        for field, value in (("fd_limit", 1024), ("rss_limit_mib", 128)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(record, dict(result, **{field: value}))

    def test_incorrect_credit_at_join(self):
        record, result = fixture("blood")
        result["samples"][2]["free"] = 4
        with self.assertRaises(ValueError):
            validate(record, result)

    def test_missing_reuse_stage(self):
        record, result = fixture("dotnet")
        result["samples"].pop()
        with self.assertRaises(ValueError):
            validate(record, result)

    def test_require_peak_and_settling_history(self):
        # Dropping both fields on every row would enable the legacy aggregate replay.
        for fields in (("observed_peak_kib",), ("settling_kib",), ("observed_peak_kib", "settling_kib")):
            record, result = fixture("rattle")
            for sample in result["samples"]:
                for field in fields:
                    del sample[field]
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                validate(record, result)

    def test_failed_measurement_retains_partial_samples_and_restores_directory(self):
        record, result = fixture("blood")
        original = Path.cwd()
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            output = root / "limits.json"

            def fail(server, path):
                self.assertEqual(Path.cwd(), root)
                self.assertEqual(server, "blood")
                path.write_text(json.dumps(dict(passed=False, samples=result["samples"][:2])))
                raise ValueError("stopped early")

            with patch.object(limits.check, "outputs", return_value=record["files"]), \
                    patch.object(limits.aggregate, "run", side_effect=fail), \
                    self.assertRaisesRegex(ValueError, "stopped early"):
                limits.measure(root, record, output)
            self.assertEqual(Path.cwd(), original)
            saved = json.loads(output.read_text())
            self.assertFalse(saved["passed"])
            self.assertEqual(saved["samples"], result["samples"][:2])

    def test_binary_change_after_success_fails_the_record(self):
        record, result = fixture("blood")
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            output = root / "limits.json"
            with patch.object(limits.check, "outputs", side_effect=[record["files"], {}]), \
                    patch.object(limits.aggregate, "run", side_effect=lambda _, p: p.write_text(json.dumps(result))), \
                    self.assertRaisesRegex(ValueError, "retained files"):
                limits.measure(root, record, output)
            self.assertFalse(json.loads(output.read_text())["passed"])
