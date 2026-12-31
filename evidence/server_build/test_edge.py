"""Replay saved nginx capacity results against the RC6 load manifests, without sockets."""
from contextlib import contextmanager
import csv
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from . import edge, test_trial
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
    def test_writer_selection_pins_the_two_commits_and_half_load_archive(self):
        records = Path(__file__).with_name("b9923a21")
        revision = "b9923a213f3c5b19a75e137ca252a088fd195573"
        probe = "65a2276205b3ba8774af704f70c7cc923979a944"
        target = edge.select_probe(records, revision, probe)
        self.assertEqual(target.digest, "8def3630f027d09c3993e1ec4a4dd894ecd1081064c460335f6e4262fdc6f736")
        self.assertEqual(target.identity()["probe_revision"], probe)
        original = edge.select(records, "dotnet", revision)
        self.assertNotIn("probe_revision", original.identity())
        self.assertNotEqual(target.digest, original.digest)
        for server, app in (("b" * 40, probe), (revision, "c" * 40), (revision, revision), (revision, None)):
            with self.subTest(server=server, app=app), self.assertRaises(ValueError):
                edge.select_probe(records, server, app)

    def test_writer_rechecks_staged_files_kit_and_archive(self):
        server, probe = "a" * 40, "c" * 40
        base, archive, _ = test_trial.PlannedOrigin.archive(self, "dotnet", probe_revision=probe)
        resources = base / "resources"
        (resources / "writer").mkdir(parents=True)
        manifest = resources / "writer/measured.json"
        (base / "load/dotnet.json").rename(manifest)
        (resources / "archives.csv").write_text(
            f"name,sha256\nwriter-half-load.zip,{edge.fingerprint(archive)}\n")
        target = edge.select_probe(base, server, probe)
        command, verify = edge.stage(base / "staged", archive, target)
        program = base / "staged" / edge.soak.PROGRAM["dotnet"]
        self.assertEqual(command, ["dotnet", str(program)])
        verify()
        for file in (program, program.with_name("Http11.dll"), target.kit, archive):
            data = file.read_bytes()
            file.write_bytes(data + b"changed")
            with self.subTest(file=file.name), self.assertRaises(ValueError):
                verify()
            file.write_bytes(data)
        verify()
        files = target.record["files"] | {str(edge.soak.PROBE / "Http11.dll"): "0" * 64}
        for altered in (dict(probe_revision=server), dict(files=files), dict(outcome_args=[])):
            manifest.write_text(json.dumps(target.record | altered))
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                edge.select_probe(base, server, probe)

    def test_replay_preserves_direction_and_requires_distinct_matching_builds(self):
        directory = Path(__file__).with_name("1b9c934e")
        for language in edge.SERVERS:
            _, expected = fixture(language)
            _, revision, record, digest, nginx = expected
            current = edge.select(directory, language, revision)
            row = json.loads((directory / "reload/drain" / f"{language}.json").read_bytes())
            program = str(edge.soak.PROGRAM[language])
            changed = dict(record, revision="a" * 40, files=record["files"] | {program: "b" * 64})
            replacement = edge.Target(current.kit, changed, "c" * 64)
            sample = dict(row, replacement=replacement.identity())
            mode = dict(across_reload=True, drain=True)
            validate(sample, *expected, **mode, replacement=replacement)
            with self.assertRaises(ValueError):
                validate(row, *expected, **mode, replacement=replacement)
            with self.assertRaises(ValueError):
                validate(sample, language, changed["revision"], changed, replacement.digest,
                         nginx, **mode, replacement=current)
            for altered in (dict(revision=revision), dict(files=record["files"]),
                            dict(route_args=["512"]), dict(passed=["left"])):
                other = edge.Target(current.kit, changed | altered, replacement.digest)
                with self.subTest(language=language, altered=altered), self.assertRaises(ValueError):
                    edge.distinct(record, digest, other)
            with self.assertRaises(ValueError):
                edge.distinct(record, digest, edge.Target(current.kit, changed, digest))

    def test_launches_the_right_files_and_rechecks_the_replacement(self):
        # Two real ZIP inventories with synthetic programs. No sockets or processes.
        with TemporaryDirectory() as directory:
            root = Path(directory)
            program = edge.soak.PROGRAM["blood"]
            nginx = root / "nginx"
            nginx.write_bytes(b"proxy")
            previous = edge.run.SERVERS["Blood"]

            def bundle(label):
                folder = root / label
                (folder / "load").mkdir(parents=True)
                archive = folder / "load-blood.zip"
                kit = folder / "blood.json"
                revision = label * 40
                kit.write_text(json.dumps(dict(language="blood", roots=2, revision=revision)))
                files = {str(program): sha256(label.encode()).hexdigest()}
                manifest = dict(language="blood", revision=revision, harness="f" * 40,
                                kit_sha256=edge.fingerprint(kit), route_args=edge.soak.route_args("blood"),
                                passed=["left", "longer-right"], files=files)
                (folder / "load/blood.json").write_text(json.dumps(manifest))
                with ZipFile(archive, "w") as source:
                    source.writestr("soak.json", json.dumps(manifest))
                    for prefix in ("apps/", "apps/longer-right/"):
                        source.writestr(prefix + str(program), label)
                (folder / "archives.csv").write_text(f"name,sha256\n{archive.name},{edge.fingerprint(archive)}\n")
                return edge.select(folder, "blood", revision), archive

            a, b = bundle("a"), bundle("b")
            for first, second, mutate in ((a, b, False), (b, a, False), (a, b, True)):
                old, archive = first
                new, next_archive = second
                row = dict(server="Blood", template=edge.reload.digest(), filesCheckedAfter=False)
                launched = {}

                @contextmanager
                def process(name, workers, capacity, *, connections):
                    path = Path(edge.run.SERVERS[name][0])
                    port = 8000 + len(launched)
                    launched[port] = path.read_text()
                    yield port, path
                    if mutate and launched[port] == new.record["revision"][0]:
                        path.write_bytes(b"changed")

                async def sequence(proxy, result, stopping):
                    self.assertEqual([launched[p] for p in proxy.origins],
                                     [old.record["revision"][0], new.record["revision"][0]])
                    self.assertEqual(stopping.read_text(), old.record["revision"][0])
                    (proxy.root / "attempts.log").touch()

                def exercise():
                    edge.exercise(root / "stage", archive, old.kit, old.record, old.digest,
                                  nginx, edge.fingerprint(nginx), row, across_reload=True, drain=True,
                                  replacement=new, replacement_archive=next_archive)

                with (patch.object(edge.reload.admission, "origin_process", process),
                      patch.object(edge.reload, "free_port", return_value=9000),
                      patch.object(edge.reload.Edge, "start"), patch.object(edge.reload, "sequence", sequence)):
                    if mutate:
                        with self.assertRaisesRegex(ValueError, "load app"):
                            exercise()
                    else:
                        exercise()
                    self.assertEqual(row["filesCheckedAfter"], not mutate)
                    self.assertIs(edge.run.SERVERS["Blood"], previous)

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
