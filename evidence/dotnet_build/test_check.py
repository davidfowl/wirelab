"""Regression tests for build identity and coverage checks, without running the SDK."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import check


class Identity(TestCase):
    def test_stale_sibling(self):
        with TemporaryDirectory() as work:
            for name, project in check.PROJECTS.items():
                folder = Path(work) / project / check.OUTPUT
                folder.mkdir(parents=True)
                for suffix in (".dll", ".pdb", ".deps.json"):
                    (folder / (name + suffix)).write_text(name)
                if name != "Http11":
                    (folder / (name + ".runtimeconfig.json")).write_text("{}")
                    for suffix in (".dll", ".pdb"):
                        (folder / ("Http11" + suffix)).write_text("Http11")
            self.assertEqual(len(check.artifacts(Path(work))), 15)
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
