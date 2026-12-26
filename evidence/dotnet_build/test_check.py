"""Regression tests for build identity and coverage checks, without running the SDK."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import check


def make_outputs(work):
    for name, project in check.PROJECTS.items():
        folder = work / project / check.OUTPUT
        folder.mkdir(parents=True)
        for suffix in (".dll", ".pdb", ".deps.json"):
            (folder / (name + suffix)).write_text(name)
        if name != "Http11":
            (folder / (name + ".runtimeconfig.json")).write_text("{}")
            for suffix in (".dll", ".pdb"):
                (folder / ("Http11" + suffix)).write_text("Http11")


class Identity(TestCase):
    def test_stale_sibling(self):
        with TemporaryDirectory() as work:
            make_outputs(Path(work))
            self.assertEqual(len(check.artifacts(Path(work))), 15)
            folder = Path(work) / check.PROJECTS["Store"] / check.OUTPUT
            (folder / "Http11.dll").write_text("earlier")
            with self.assertRaisesRegex(ValueError, "different Http11.dll"):
                check.artifacts(Path(work))


class ServerReport(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        kit = self.root / "conformance"
        kit.mkdir()
        rows = []
        cases = []
        for profile, (name, count) in check.PROFILES.items():
            case = dict(id=profile + ".sample", passed=True, schedules=count)
            cases.append(case)
            flags = ["--shutdown"] if profile == "shutdown" else []
            rows.append(dict(profile=profile, status="passed", command=check.command(name, *flags),
                             untested=[], passedSchedules=count, results=[case]))
        (kit / "cases.json").write_text(json.dumps(dict(cases=cases)))
        self.report = dict(required=sorted(check.PROFILES), candidates={check.NAME: rows},
                           failedProfiles=0, passedSchedules=374)
        for key, (arg, count) in check.PROBES.items():
            self.report[key] = {check.NAME: dict(status="passed", passedSchedules=count,
                                                 command=check.command("Checks", arg))}
        for key, file in check.INPUTS.items():
            (kit / file).touch()
            self.report[key] = check.digest((kit / file).read_bytes())
        check.validate(self.root, self.report)

    def test_proof_input(self):
        make_outputs(self.root)
        record = dict(files=check.hashes(check.artifacts(self.root)),
                      serverChecks=check.validate(self.root, self.report))
        (self.root / "server-report.json").write_text(json.dumps(self.report))
        self.assertEqual(check.tested_library(self.root, record),
                         self.root / check.PROJECTS["Checks"] / check.OUTPUT / "Http11.dll")
        record["serverChecks"]["schedules"]["stream"] -= 1
        with self.assertRaisesRegex(ValueError, "different server coverage"):
            check.tested_library(self.root, record)
        record["files"]["Http11.dll"] = "other build"
        with self.assertRaisesRegex(ValueError, "kit differs"):
            check.tested_library(self.root, record)

    def test_different_binary(self):
        self.report["candidates"][check.NAME][0]["command"] = check.command("Checks")
        with self.assertRaisesRegex(ValueError, "wrong server binary"):
            check.validate(self.root, self.report)

    def test_partial_results(self):
        self.report["candidates"][check.NAME][0]["results"].clear()
        with self.assertRaisesRegex(ValueError, "missing server cases"):
            check.validate(self.root, self.report)

    def test_missing_handoff(self):
        self.report["serverHandoffs"][check.NAME]["passedSchedules"] -= 1
        with self.assertRaisesRegex(ValueError, "incomplete serverHandoffs"):
            check.validate(self.root, self.report)

    def test_wrong_observer(self):
        self.report["observerSha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "unexpected run.py"):
            check.validate(self.root, self.report)
