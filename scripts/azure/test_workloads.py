"""Check the Azure dispatch choices and archive handoff without provisioning."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from . import lifecycle, provision, recovery

SHA = "a" * 40
RC11 = "d994cb7ca370ceeabe4c288828105b030e11af51"
WORKFLOWS = Path(".github/workflows")
SERVICES = ("units", "managed", "queue")
RC12_ROLLOUTS = ("rc12", "managed-rc12", "queue-rc12")
ROLLOUTS = (*SERVICES, "rc11", *RC12_ROLLOUTS)


class Workloads(TestCase):
    def test_azure_dispatch(self):
        workflow = (WORKFLOWS / "azure-tests.yml").read_text()
        modes = re.search(r"options: \[([a-z, ]+)\]", workflow)[1].split(", ")
        self.assertCountEqual(modes, lifecycle.LIFETIME)
        options = re.findall(r"^          - ([a-z0-9-]+)$", workflow, re.M)
        self.assertEqual(len(options), len(set(options)))
        self.assertTrue(set(ROLLOUTS) <= set(options))
        seen = set()
        for mode in modes:
            self.assertTrue(Path(f"scripts/azure/{mode}.sh").is_file())
            self.assertIn(f"'{mode}'", Path("scripts/azure/trial.bicep").read_text())
            for workload in options:
                env = dict(GITHUB_SHA=SHA, MODE=mode, WORKLOAD=workload,
                           RATE="100", DRIFT_PPB="1", ERROR_NS="1")
                if workload in ("managed-rc12", "queue-rc12"):
                    env.update(REVIEWED_SHA=SHA, WIRELAB_VM_GENERATION="v7")
                if mode in ("recovery", "candidate"):
                    env["REVISION"] = RC11
                try:
                    plan = provision.plan(env)
                except ValueError:
                    continue
                seen.add(workload)
                if workload in ROLLOUTS:
                    self.assertEqual(mode, "rollout")
                if workload.startswith("soak-"):
                    self.assertEqual(mode, "benchmark")
                    self.assertEqual(workload, plan["WORKLOAD"] + "-" + plan["HOURS"] + "h")
                else:
                    self.assertNotIn("HOURS", plan)
                if mode in ("benchmark", "qualification", "candidate"):
                    self.assertFalse(provision.archives(plan))
        self.assertEqual(seen, set(options))
        for mode in ("benchmark", "candidate"):
            self.assertIn("inputs.mode != '" + mode + "'", workflow.split("  watch2:")[0])
            self.assertGreaterEqual(lifecycle.LIFETIME[mode], 6 * 3600)

    def test_no_hosted_launchers(self):
        for name in ("benchmark", "origin-recovery", "origin-rollout", "origin-service", "nightly-soak",
                     "release-build", "server-qualification", "full-verify"):
            self.assertFalse((WORKFLOWS / f"{name}.yml").exists())
        text = (WORKFLOWS / "azure-tests.yml").read_text()
        self.assertIn("default: false", text.split("      provision:")[1])
        self.assertNotRegex(text, r"scripts/azure/(?:guest|verify|candidate|benchmark|rollout|load|recovery|qualification|c17)\.sh")
        self.assertIn("  push:", (WORKFLOWS / "fast-checks.yml").read_text())

    def test_invalid_or_ambiguous_inputs(self):
        for mode, workload in (("candidate", ""), ("recovery", "half"), ("benchmark", "default"),
                               ("benchmark", "soak-aot"), ("benchmark", "soak-go-9h"),
                               ("qualification", "rc11"), ("verify", "mixed"), ("rollout", "half")):
            with self.subTest(mode=mode, workload=workload), self.assertRaises(ValueError):
                provision.plan(dict(MODE=mode, WORKLOAD=workload, GITHUB_SHA=SHA))
        with self.assertRaises(ValueError):
            provision.plan(dict(MODE="rollout", WORKLOAD="rc11", GITHUB_SHA=SHA,
                                ROLLOUT_RSS_SHA=SHA, WIRELAB_VM_GENERATION="v7"))

    def test_archives_bound_to_the_request(self):
        baseline = dict(MODE="load", RATE="100", DRIFT_PPB="1", ERROR_NS="1", GITHUB_SHA=SHA)
        self.assertEqual(set(provision.archives(provision.plan(baseline))), {"RC10_ZIP"})
        plan = provision.plan(baseline | dict(REVISION=RC11))
        self.assertEqual(provision.archives(plan), recovery.inputs(RC11))
        self.assertEqual(provision.inputs("verify", recovery.RC10)["RC10_ZIP"],
                         recovery.inputs(recovery.RC10)["LOAD_ZIP"])
        self.assertEqual(set(provision.inputs("rollout", SHA, "rc11")), {"RC10_ZIP", "RC11_ZIP"})
        self.assertEqual(provision.inputs("rollout", SHA, "rc11")["RC10_ZIP"]["name"], "load-dotnet.zip")

    def test_rollouts_keep_the_frozen_pair(self):
        for workload in (*SERVICES, *RC12_ROLLOUTS):
            with self.subTest(workload=workload):
                env = dict(MODE="rollout", WORKLOAD=workload, GITHUB_SHA=SHA,
                           REVIEWED_SHA=SHA, WIRELAB_VM_GENERATION="v7")
                plan = provision.plan(env)
                self.assertEqual(plan["WORKLOAD"], workload)
                inputs = provision.archives(plan)
                if workload in RC12_ROLLOUTS:
                    self.assertEqual([(key, row["name"], row["artifact"]) for key, row in inputs.items()],
                                     [("RC11_ZIP", "load-dotnet.zip", "18412286547"),
                                      ("RC12_ZIP", "load-dotnet.zip", "18424282607")])
                else:
                    self.assertEqual({key: row["artifact"] for key, row in inputs.items()},
                                     {"RC9_ZIP": "18321566346", "RC10_ZIP": "18345561612"})
                if workload in ("managed-rc12", "queue-rc12"):
                    with self.assertRaises(ValueError):
                        provision.plan(env | dict(REVIEWED_SHA=""))
                for change in (dict(ROLLOUT_RSS_SHA=SHA), dict(REVIEWED_SHA=RC11),
                               dict(WIRELAB_VM_GENERATION="v5")):
                    with self.assertRaises(ValueError):
                        provision.plan(env | change)

    def test_candidate_artifact_to_recovery(self):
        app = b"recorded payload"
        def trial(folder, status="0", revision=RC11, digest=None, inner=None, harness=RC11):
            tgz = BytesIO()
            with tarfile.open(fileobj=tgz, mode="w:gz") as tar:
                for path, data in (("./archives/load-dotnet.zip", app),
                                   ("./receipt", f"candidate {harness} {revision} {status}".encode())):
                    info = tarfile.TarInfo(path)
                    info.size = len(data)
                    tar.addfile(info, BytesIO(data))
            container = BytesIO()
            with ZipFile(container, "w") as outer:
                outer.writestr("results.tgz", tgz.getvalue())
            row = dict(artifact="123", bytes=str(len(app)), sha256=inner or sha256(app).hexdigest(),
                       container_sha256=digest or sha256(container.getvalue()).hexdigest())
            def invoke(args, **kwargs):
                if args[0] == "gh":
                    kwargs["stdout"].write(container.getvalue())
            with patch.object(provision, "archives", return_value={"LOAD_ZIP": row}), \
                    patch.object(provision.subprocess, "run", side_effect=invoke):
                provision.prepare(dict(MODE="recovery", REVISION=RC11, HARNESS=SHA), Path(folder))
            self.assertEqual((Path(folder) / "LOAD_ZIP").read_bytes(), app)

        with TemporaryDirectory() as folder:
            trial(folder)
        for bad in (dict(status="1"), dict(harness=SHA), dict(revision=SHA), dict(digest="b" * 64), dict(inner="b" * 64)):
            with self.subTest(bad=bad), TemporaryDirectory() as folder, self.assertRaises(ValueError):
                trial(folder, **bad)
