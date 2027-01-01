"""Azure release orchestration with fixture kits, no compiler or network."""
import csv
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from evidence.server_build import check, soak, test_download, test_soak
from scripts.azure import candidate

HARNESS = "b" * 40


class Archives(TestCase):
    def test_six_archives_and_their_digests(self):
        test_download.Downloads.setUp(self)
        archives = Path(self.enterContext(TemporaryDirectory()))
        for language in check.NAMES:
            roots, kept, record, _ = test_soak.Soak.pair(self, language)
            revision = record["revision"]
            check.retain(language, roots, kept, record)
            kit = kept / f"{language}.json"
            kit.write_text(json.dumps(record, indent=2) + "\n")
            (kept / "packages.txt").write_text("fixture\n")
            candidate.pack(kept, archives, language)
            load = kept.parent / "load"
            with (patch.object(soak.subprocess, "check_output", return_value=HARNESS),
                  patch.object(soak, "prepare", side_effect=lambda work, saved, apps: soak.stage(roots, saved, apps)),
                  patch.object(soak, "exercise")):
                soak.qualify(kept.parent, kit, language, revision, load)
            candidate.pack(load, archives, "load-" + language)

        with self.assertRaises(ValueError):
            candidate.verify(archives, revision, "c" * 40)
        sidecar = archives / "load-rattle.sha256"
        original = sidecar.read_text()
        sidecar.write_text("0" * 64)
        with self.assertRaises(ValueError):
            candidate.verify(archives, revision, HARNESS)
        self.assertFalse((archives / "archives.csv").exists())
        sidecar.write_text(original)
        candidate.verify(archives, revision, HARNESS)
        with (archives / "archives.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertCountEqual([row["name"] for row in rows],
                              [f"{kind}-{lang}.zip" for kind in ("candidate", "load") for lang in check.NAMES])
        for row in rows:
            path = archives / row["path"]
            self.assertEqual(path.name, row["name"].removeprefix("candidate-"))
            self.assertEqual(path.stat().st_size, int(row["bytes"]))
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), row["sha256"])
            self.assertEqual(path.with_suffix(".sha256").read_text().strip(), row["sha256"])

    def test_failed_load_keeps_only_its_report(self):
        results = Path(self.enterContext(TemporaryDirectory()))
        work = Path(self.enterContext(TemporaryDirectory()))
        (results / "archives").mkdir()

        def run(command, **options):
            self.assertTrue(options["check"])
            if "evidence.server_build.check" in command:
                (work / "kept").mkdir()
                options["stdout"].write(b"record")
            if "evidence.server_build.limits" in command:
                (results / "limits-dotnet.json").write_text("limits")
            if "evidence.server_build.soak" in command:
                (work / "load").mkdir()
                (work / "load/soak.json").write_text("failed")
                (work / "load/program").write_text("partial")
                raise subprocess.CalledProcessError(1, command)

        with (patch.dict(os.environ), patch.object(candidate.subprocess, "run", side_effect=run),
              self.assertRaises(subprocess.CalledProcessError)):
            candidate.build("dotnet", "a" * 40, results, work)
        self.assertTrue((results / "archives/dotnet.zip").is_file())
        self.assertFalse((results / "archives/load-dotnet.zip").exists())
        self.assertEqual((results / "limits-dotnet.json").read_text(), "limits")
        self.assertEqual((results / "failed-load-dotnet/soak.json").read_text(), "failed")
        self.assertFalse(list(results.rglob("program")))


class Guest(TestCase):
    def run_guest(self, mode, fail, status=17):
        root = Path(self.enterContext(TemporaryDirectory()))
        for name in ("scripts/azure", "examples/blood", "tests/library/blood"):
            (root / name).mkdir(parents=True)
        (root / "scripts/azure/tools.sh").write_text(r"""
git() { echo "$HARNESS"; }
dotnet() { :; }
lean() { :; }
blood() { :; }
rustc() { :; }
timeout() { if [[ $1 == -k ]]; then shift 2; fi; shift; "$@"; }
python3() {
    echo "$* sha=${GITHUB_SHA:-}" >> "$TMPDIR/commands"
    if [[ $* == *"$FAIL"* ]]; then return 17; fi
}
""")
        script = Path(__file__).with_name(f"{mode}.sh").resolve()
        run = subprocess.run(["bash", script], cwd=root, capture_output=True, text=True,
                             env=dict(PATH=os.defpath, TMPDIR=str(root), RESULTS=str(root),
                                      REVISION=HARNESS, HARNESS=HARNESS, FAIL=fail))
        self.assertEqual(run.returncode, status, run.stderr)
        return (root / "commands").read_text()

    def test_success_without_reports_fails(self):
        for mode in ("candidate", "qualification"):
            with self.subTest(mode=mode):
                self.run_guest(mode, "no failures", status=1)

    def test_language_failure_skips_pairs_but_finishes_matrix(self):
        commands = self.run_guest("candidate", "candidate dotnet")
        self.assertIn("candidate blood", commands)
        self.assertIn("candidate rattle", commands)
        self.assertNotIn("server_build.pairs", commands)

    def test_pair_failure_still_checks_writer_and_load_apps(self):
        commands = self.run_guest("candidate", "server_build.pairs")
        self.assertIn("server_build.writer", commands)
        self.assertIn("candidate verify", commands)

    def test_qualification_failure_keeps_other_observations(self):
        commands = self.run_guest("qualification", "aggregate csharp")
        self.assertIn("aggregate blood", commands)
        self.assertIn("aggregate rattle-compat", commands)
        self.assertIn("--compat", commands)
        for name in ("csharp", "blood"):
            self.assertIn(f"progress {name}", commands)
            self.assertIn(f"{name}.jsonl sha={HARNESS}", commands)
