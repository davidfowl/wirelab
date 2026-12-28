"""Use the conformance reporter and schedule generators without launching servers."""
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import coverage

ROOT = Path(__file__).resolve().parents[2]
KIT = ROOT / "conformance"
# The standalone suite loads its sibling observers by filename.
with patch.object(sys, "path", [str(KIT), *sys.path]):
    from conformance import suite


def observe(profile, cases, command, port):
    for case in cases:
        if profile in ("server", "stream"):
            count = sum(1 for _ in suite.run.server_exchanges(case))
        elif profile == "storage":
            count = sum(1 for _ in suite.run.storage_exchanges(case))
        elif profile == "pressure":
            count = 2 + len(list(suite.run.recovery_schedules(case["slots"])))
        else:
            count = 1
        yield dict(id=case["id"], passed=True, schedules=count)


@cache
def report(name):
    with (patch.object(suite.run, "observe", observe),
          patch.object(suite.request_body, "check", return_value=len(list(suite.request_body.schedules()))),
          patch.object(suite.server_handoff, "check", return_value=len(list(suite.server_handoff.schedules())))):
        return suite.report((KIT / "project.json").read_bytes(), (KIT / "cases.json").read_bytes(),
                            (), servers=[name])


def sample(name, root=ROOT):
    if root != ROOT:
        kit = root / "conformance"
        kit.mkdir()
        for filename in [*coverage.INPUTS.values(), "upgrade_fields.py"]:
            (kit / filename).write_bytes((KIT / filename).read_bytes())
    return json.loads(json.dumps(report(name)))


class Coverage(TestCase):
    def test_all_servers(self):
        for name in (".NET 11", "Blood", "Native Rattle"):
            with self.subTest(name=name):
                checked = coverage.validate(ROOT, sample(name), name)
                self.assertEqual(checked["schedules"], dict(server=297, storage=28, stream=11, admission=4,
                                                          pressure=10, shutdown=24, requestBodies=48,
                                                          serverHandoffs=3486))
                self.assertEqual(checked["inputs"], {file: sha256((KIT / file).read_bytes()).hexdigest()
                                                     for file in coverage.INPUTS.values()})

    def test_wrong_adapter_or_slots(self):
        for name in coverage.ADAPTERS:
            for row in sample(name)["candidates"][name]:
                if row["profile"] not in coverage.PROFILES:
                    continue
                data = sample(name)
                actual = next(r for r in data["candidates"][name] if r["profile"] == row["profile"])
                if row["profile"] == "pressure":
                    actual["slots"] -= 1
                    with self.assertRaisesRegex(ValueError, "wrong pressure slots"):
                        coverage.validate(ROOT, data, name)
                    actual["slots"] += 1
                actual["command"][-1] = "other"
                with self.assertRaisesRegex(ValueError, f"wrong {row['profile']} binary"):
                    coverage.validate(ROOT, data, name)

    def test_matching_wrong_executable_in_manifest_and_report(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            data = sample("Blood", root)
            path = root / "conformance/project.json"
            path.write_text(path.read_text().replace("examples/blood/hello", "other"))
            data["manifestSha256"] = sha256(path.read_bytes()).hexdigest()
            for row in data["candidates"]["Blood"]:
                if row["profile"] in ("server", "storage"):
                    row["command"] = ["other"]
            with self.assertRaisesRegex(ValueError, "wrong server binary"):
                coverage.validate(root, data, "Blood")

    def test_missing_or_failed_case_and_shifted_count(self):
        name = "Native Rattle"
        for change in ("missing", "duplicate", "failed", "shifted"):
            data = sample(name)
            results = data["candidates"][name][0]["results"]
            if change == "missing":
                results.pop()
            elif change == "duplicate":
                results[1]["id"] = results[0]["id"]
            elif change == "failed":
                results[1]["passed"] = False
            else:
                results[0]["schedules"] -= 1
                results[1]["schedules"] += 1
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "missing server cases"):
                coverage.validate(ROOT, data, name)

    def test_wrong_selection(self):
        data = sample("Blood")
        with self.assertRaisesRegex(ValueError, "wrong server selection"):
            coverage.validate(ROOT, data, "Native Rattle")
        data["candidates"]["Blood"].pop(0)
        with self.assertRaisesRegex(ValueError, "missing server profile"):
            coverage.validate(ROOT, data, "Blood")

    def test_scripted_probes(self):
        for name in coverage.ADAPTERS:
            for key in coverage.PROBES:
                for edit in ({"command": ["other"]}, {"status": "failed"}, {"passedSchedules": 1}):
                    data = sample(name)
                    data[key][name].update(edit)
                    with self.subTest(name=name, key=key, edit=edit), self.assertRaisesRegex(ValueError, key):
                        coverage.validate(ROOT, data, name)

    def test_input_hashes(self):
        for key in (*coverage.INPUTS, "upgradeFieldsSha256"):
            data = sample("Blood")
            data[key] = "changed"
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "unexpected"):
                coverage.validate(ROOT, data, "Blood")
