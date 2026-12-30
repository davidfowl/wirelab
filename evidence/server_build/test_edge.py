"""Replay saved nginx capacity results against the RC6 load manifests, without sockets."""
import csv
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from . import edge
from .edge import validate


def fixture(language):
    root = Path(__file__).with_name("1b9c934e")
    record = json.loads((root / "load" / f"{language}.json").read_text())
    with (root / "archives.csv").open() as stream:
        digest, = [r["sha256"] for r in csv.DictReader(stream) if r["name"] == f"load-{language}.zip"]
    row = json.loads((root / "interop" / "edge" / f"{language}.json").read_text())
    manifest = (root / "interop" / "SHA256SUMS").read_text().splitlines()
    nginx, = [entry.split()[0] for entry in manifest if entry.endswith("  peers/nginx/objs/nginx")]
    return row, (language, record["revision"], record, digest, nginx)


class Edge(TestCase):
    def test_all_three_load_apps(self):
        for language in ("dotnet", "blood", "rattle"):
            with self.subTest(language=language):
                row, expected = fixture(language)
                self.assertIsNone(validate(row, *expected))

    def test_missing_observations(self):
        row, expected = fixture("dotnet")
        for field in row:
            incomplete = row.copy()
            del incomplete[field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(incomplete, *expected)

    def test_wrong_build_settings_or_progress(self):
        row, expected = fixture("rattle")
        files = row["files"] | {"src/rattle/bazel-bin/soak": "0" * 64}
        for field, value in dict(server="Blood", revision="a" * 40, archive="a" * 64, files=files,
                                 filesCheckedAfter=False, connections=512, workers=8, nginx="b" * 64,
                                 template="c" * 64, free=sorted(row["free"]), gets=[200, 503],
                                 checked=55, drained=False, last_free=33554430, log_rows=57).items():
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate(row | {field: value}, *expected)

    def test_both_workers_and_exactly_one_replacement(self):
        row, expected = fixture("blood")
        for change in (dict(held=55), dict(rejected=0), dict(replacement=2),
                       dict(split=[56]), dict(split=[0, 56]), dict(split=[27, 28])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(dict(row, proxy=row["proxy"] | change), *expected)

    def test_changed_program_after_launch_cannot_pass(self):
        row, (language, _, record, _, _) = fixture("blood")
        row["filesCheckedAfter"] = False
        with TemporaryDirectory() as directory:
            root = Path(directory)
            nginx = root / "nginx"
            nginx.write_bytes(b"proxy")
            kit = Path(__file__).with_name("1b9c934e") / "blood.json"
            archive = root / "load.zip"
            program = edge.soak.PROGRAM[language]
            with ZipFile(archive, "w") as source:
                source.writestr("apps/" + str(program), b"app")
            record["files"] = {str(program): sha256(b"app").hexdigest()}
            original = edge.run.SERVERS["Blood"]

            def change(name, proxy, result):
                self.assertEqual(edge.run.SERVERS[name], [str(root / program)])
                (root / program).write_bytes(b"other")

            with (patch.object(edge.soak, "verify", return_value=record),
                  patch.object(edge.capacity, "check", side_effect=change) as check,
                  self.assertRaisesRegex(ValueError, "load app")):
                edge.exercise(root, archive, kit, record, edge.fingerprint(archive),
                              nginx, edge.fingerprint(nginx), row)
            check.assert_called_once()
            self.assertIs(edge.run.SERVERS["Blood"], original)
            self.assertFalse(row["filesCheckedAfter"])
