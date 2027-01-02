"""Exercise the Actions/guest boundary without Azure or a real HTTP trial."""
import json
from pathlib import Path
import os
import re
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import time
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError

from . import provision, watch

SHA = "a" * 40


class PipelineTests(TestCase):
    def test_inputs(self):
        self.assertEqual(provision.plan(dict(GITHUB_SHA=SHA, MODE="verify"))["REVISION"], SHA)
        settings = dict(GITHUB_SHA=SHA, MODE="load", RATE="100", DRIFT_PPB="10", ERROR_NS="1")
        self.assertEqual(provision.plan(settings)["RATE"], "100")
        for change in (dict(REVISION="main"), dict(REVISION="b" * 40), dict(MODE="custom"),
                       dict(RATE="300"), dict(ERROR_NS=""), dict(DRIFT_PPB="0"), dict(ERROR_NS="1\n")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                provision.plan(settings | change)
        for mode, count in (("verify", 0), ("rollout", 2), ("load", 1)):
            self.assertEqual(len(provision.inputs(mode)), count)

    def test_reviewed_harness_and_generation(self):
        for mode in ("verify", "rollout", "load"):
            settings = dict(GITHUB_SHA=SHA, MODE=mode, REVIEWED_SHA=SHA, WIRELAB_VM_GENERATION="v7",
                            RATE="100", DRIFT_PPB="10", ERROR_NS="1")
            if mode == "verify":
                settings["REVISION"] = "b" * 40
            plan = provision.plan(settings)
            self.assertEqual(plan["HARNESS"], SHA)
            self.assertEqual(plan["REVISION"], settings.get("REVISION", SHA))
            for change in (dict(GITHUB_SHA="c" * 40), dict(REVIEWED_SHA="main"),
                           dict(WIRELAB_VM_GENERATION="v5"), dict(WIRELAB_VM_GENERATION="")):
                with self.subTest(mode=mode, change=change), self.assertRaises(ValueError):
                    provision.plan(settings | change)

    def test_load_sizes_and_guest_record(self):
        guest = Path("scripts/azure/guest.sh").read_text().split("esac\n", 1)[1].split("\n{\n", 1)[0]
        for generation in ("v5", "v7"):
            size = "Standard_D4s_" + generation
            with self.subTest(generation=generation), patch.object(provision, "az", return_value=size) as az:
                hosts = provision.load_hosts("wl-123-1", generation)
                self.assertEqual(len(az.call_args_list), 2)
                for role, call in zip(("origin", "driver"), az.call_args_list, strict=True):
                    self.assertEqual(call.args, ("vm", "show", "-g", provision.GROUP, "--name",
                                                 "wl-123-1-" + role, "--query", "hardwareProfile.vmSize"))
                    self.assertTrue(call.kwargs["private"])
            for change in ({}, {"DRIVER_SIZE": ""}, {"ORIGIN_SIZE": "Standard_D8s_v7"},
                           {"HARNESS": "b" * 40}, {"MODE": "rollout"}, {"MODE": "verify"}):
                with self.subTest(change=change), TemporaryDirectory() as tmp:
                    env = dict(MODE="load", RESULTS=tmp, REVISION=SHA, HARNESS=SHA) | hosts | change
                    run = subprocess.run(["bash", "-euc", guest], env=env, capture_output=True)
                    record = Path(tmp, "load-hosts.json")
                    self.assertEqual(run.returncode == 0, not change or "MODE" in change, run.stderr)
                    self.assertEqual(record.exists(), not change)
                    if not change:
                        self.assertEqual(json.loads(record.read_text()), dict(harness=SHA, origin=size, driver=size))

    def test_managed_rehearsal_records_only_the_single_origin(self):
        with patch.object(provision, "az", return_value="Standard_D4s_v7") as az:
            self.assertEqual(provision.load_hosts("wl-123-1", "v7", ("origin",)),
                             {"ORIGIN_SIZE": "Standard_D4s_v7"})
            az.assert_called_once_with("vm", "show", "-g", provision.GROUP, "--name",
                                       "wl-123-1-origin", "--query", "hardwareProfile.vmSize", private=True)

    def test_wrong_load_generation(self):
        for sizes in (["Standard_D4s_v5"], ["Standard_D4s_v7", "Standard_D4s_v5"], ["Standard_D4s_v7", None]):
            with self.subTest(sizes=sizes), patch.object(provision, "az", side_effect=sizes):
                with self.assertRaises(ValueError):
                    provision.load_hosts("wl-123-1", "v7")

    def test_load_outcomes_with_and_without_extra_stream(self):
        # Run the guest's actual scoring path with no server, SSH or cgroups.
        scoring = Path("scripts/azure/load.sh").read_text().split('out="$RESULTS/trial"', 1)[1]
        stub = r"""
set -euo pipefail
status=2
out="$RESULTS/trial"
candidate=() tier=() harness=x NGINX=x counter=x leaf=x DRIFT_PPB=1 ERROR_NS=1
mkdir "$out"
timeout() {
    echo "$*" > "$RESULTS/command"
    echo '{}' > "$out/score.json"
    return "$CODE"
}
python3() {
    case "$3" in
        evidence.server_build.trial) echo '{}'; return "$CODE" ;;
        bench.soak.origin.split.application)
            echo "{\"misses\": [], \"control\": false, \"stress\": $STRESS}"
            return "$APP" ;;
        bench.soak.origin.split.witness) return "$AUDIT" ;;
        *) exit 99 ;;
    esac
}
"""
        for rate, code, app, audit, expected in (
            (100, 0, 0, None, 0), (100, 0, 0, 0, 0), (200, 0, 0, 1, 2),
            (100, 1, 0, 1, 1), (200, 0, 1, 1, 1), (400, 3, 3, 0, 3),
            (400, 3, 3, 1, 2), (400, 3, 1, 1, 1),
        ):
            with self.subTest(rate=rate, code=code, app=app, audit=audit), TemporaryDirectory() as tmp:
                env = dict(PATH=os.environ["PATH"], RESULTS=tmp, RATE=str(rate), CODE=str(code),
                           APP=str(app), STRESS=str(rate == 400).lower(), AUDIT=str(audit))
                if audit is not None:
                    env["LOAD_WITNESS"] = "1"
                result = subprocess.run(["bash", "-c", stub + scoring + '\nexit "$status"'], env=env,
                                        capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, expected, result.stderr)
                command = (Path(tmp) / "command").read_text()
                self.assertEqual("--witness" in command, audit is not None)
                self.assertEqual((Path(tmp) / "timing.json").exists(), audit is not None)

    def test_timing_diagnostic_requires_explicit_load_pin(self):
        settings = dict(GITHUB_SHA=SHA, MODE="load", WIRELAB_VM_GENERATION="v7",
                        RATE="100", DRIFT_PPB="10", ERROR_NS="1", REVIEWED_SHA=SHA)
        self.assertNotIn("LOAD_WITNESS", provision.plan(settings))
        settings["LOAD_WITNESS_SHA"] = SHA
        self.assertEqual(provision.plan(settings)["LOAD_WITNESS"], "1")
        for change in (dict(LOAD_WITNESS_SHA="b" * 40), dict(WIRELAB_VM_GENERATION="v5"),
                       dict(MODE="verify"), dict(MODE="rollout"), dict(ERROR_NS=""), dict(DRIFT_PPB="0")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                provision.plan(settings | change)

    def test_rollup_pinned_before_deployment(self):
        settings = dict(GITHUB_SHA=SHA, MODE="rollout", WIRELAB_VM_GENERATION="v7")
        self.assertNotIn("RSS_ROLLUP", provision.plan(settings))
        settings["ROLLOUT_RSS_SHA"] = SHA
        self.assertEqual(provision.plan(settings)["RSS_ROLLUP"], "1")
        for change in (dict(GITHUB_SHA="b" * 40), dict(WIRELAB_VM_GENERATION="v5"),
                       dict(WIRELAB_VM_GENERATION=""), dict(MODE="verify"), dict(MODE="load")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                provision.plan(settings | change)

    def test_live_workflow_boundaries(self):
        workflows = Path(".github/workflows")
        for name, jobs in (("tests", ("launch", "watch1", "watch2", "watch3", "teardown")),
                           ("watch", ("collect",)), ("cleanup", ("sweep",))):
            text = (workflows / f"azure-{name}.yml").read_text()
            triggers = text.split("\non:\n", 1)[1].split("\n\n", 1)[0]
            self.assertNotIn("pull_request", triggers)
            self.assertNotIn("push:", triggers)
            for job in jobs:
                block = re.split(r"^  [a-z0-9]+:", text.split(f"\n  {job}:\n", 1)[1],
                                 maxsplit=1, flags=re.MULTILINE)[0]
                match = re.search(r"^    if: >-\n((?:      .+\n)+)", block, re.MULTILINE)
                self.assertIsNotNone(match, job)
                guard = " ".join(match[1].split())
                if name != "cleanup":
                    self.assertNotIn("||", guard)
                self.assertIn("github.ref == 'refs/heads/main'", guard)
                self.assertIn("github.event_name == 'workflow_dispatch'", guard)
                self.assertIn("github.actor_id == '95136'", guard)
                self.assertIn("github.triggering_actor == 'davidfowl'", guard)
                if job == "launch":
                    self.assertIn("inputs.provision && github.run_attempt == '1'", guard)
                    self.assertIn("vars.WIRELAB_AZURE_ENABLED == 'true'", guard)
                    self.assertIn("vars.WIRELAB_AZURE_CLIENT_ID != ''", guard)

    def test_group_deployment_contract(self):
        for mode in ("load", "rollout", "verify"):
            for generation in ("v5", "v7"):
                with self.subTest(mode=mode, generation=generation), patch.object(provision, "az") as az:
                    provision.deploy("123-1", 1800000000, mode, generation, "ssh-ed25519 AAAA")
                    az.assert_called_once()
                    args = az.call_args.args
                    self.assertEqual(args[:7], ("deployment", "group", "create", "-g",
                                                "wirelab-testing", "-n", "wl-123-1"))
                    self.assertEqual(args[7:9], ("--mode", "Incremental"))
                    self.assertTrue(Path(args[10]).is_file())
                    self.assertEqual(set(args[12:]), {
                        "prefix=wl-123-1", "storageName=" + provision.storage("123-1"),
                        "containerName=trial", f"mode={mode}", f"generation={generation}",
                        "shutdownUtc=0800", "publicKey=ssh-ed25519 AAAA",
                    })

    def test_reject_unknown_vm_generation_before_reserving(self):
        with patch.dict(os.environ, WIRELAB_VM_GENERATION="v99"), patch.object(provision, "reserve") as reserve:
            with self.assertRaises(ValueError):
                provision.launch({"MODE": "verify"}, None)
            reserve.assert_not_called()

    def test_guest_must_finish_bootstrap(self):
        for code, message in [
            ("ComponentStatus/StdOut/succeeded", "WIRELAB_OK\n"),
            ("ProvisioningState/succeeded", "Enable succeeded:\n[stdout]\nWIRELAB_OK\n\n[stderr]\n"),
        ]:
            with patch.object(provision, "az", return_value={"value": [dict(message=message, code=code)]}):
                self.assertTrue(provision.invoke("vm", "true").endswith("WIRELAB_OK"))
        with patch.object(provision, "az", return_value={"value": [
                dict(message="[stdout]\n[stderr]\nWIRELAB_OK", code="ProvisioningState/succeeded")]}):
            with self.assertRaises(ValueError):
                provision.invoke("vm", "false")

    def test_capture_even_on_failure(self):
        script = Path("scripts/azure/execute.sh").resolve()
        for status in (0, 1, 124):
            with self.subTest(status=status), TemporaryDirectory() as temp:
                base = Path(temp)
                repo = base / "repo"
                (repo / "scripts/azure").mkdir(parents=True)
                (repo / "scripts/azure/guest.sh").write_text(f"echo diagnostics\nexit {status}\n")
                (base / "upload-url").write_text("unused")
                curl = base / "curl"
                curl.write_text('#!/bin/sh\ngrep -q unused && test -s "$PWD/../results.tgz"\n')
                curl.chmod(0o700)
                env = dict(os.environ, MODE="verify", HARNESS=SHA, REVISION=SHA, PATH=temp + ":" + os.environ["PATH"])
                run = subprocess.run(["bash", script, str(int(time.time()) + 1200)], cwd=repo, env=env)
                self.assertEqual(run.returncode, status)
                archive = base / "results.tgz"
                self.assertEqual(watch.receipt(archive, "verify", SHA, SHA), status)
                with self.assertRaises(ValueError):
                    watch.receipt(archive, "verify", SHA, "b" * 40)
                with tarfile.open(archive) as tar:
                    self.assertEqual(set(tar.getnames()), {".", "./receipt", "./guest.log"})

    def test_incomplete_run(self):
        with patch.object(watch, "group"), patch.object(watch, "lease", return_value=("123-1", 2000000000)), \
             patch.object(watch, "run_id", return_value="123-1"), patch.object(watch, "blob_url"), \
             patch.object(watch, "urlopen", side_effect=HTTPError("", 404, "", {}, None)), \
             patch.object(watch.time, "sleep"), patch.object(watch.time, "time") as now:
            for last in (False, True):
                now.side_effect = [1800000000, 1800000000, 1800100000]
                if last:
                    with self.assertRaises(ValueError):
                        watch.collect(None, last)
                else:
                    self.assertFalse(watch.collect(None, last))

    def test_stress_cannot_pass_service(self):
        self.assertIn("observation", watch.outcome(3, "load", "400"))
        self.assertIn("success", watch.outcome(0, "load", "100"))
        for code, rate in [(0, "400"), (3, "100"), (2, "200"), (1, "100")]:
            with self.assertRaises(ValueError):
                watch.outcome(code, "load", rate)
