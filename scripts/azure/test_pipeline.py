"""Exercise the Actions/guest boundary without Azure or a real HTTP trial."""
from pathlib import Path
import os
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
