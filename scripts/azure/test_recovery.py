"""Check candidate selection and guest dispatch without starting a server or VM."""
import csv
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from . import recovery

RC11 = "d994cb7ca370ceeabe4c288828105b030e11af51"


class RecoveryTests(TestCase):
    def test_reviewed_inputs(self):
        for revision, name, artifact in (
            (RC11, "load-dotnet.zip", "18412286547"),
            (recovery.RC10, "writer-half-load.zip", "18345561612"),
        ):
            with self.subTest(revision=revision):
                row = recovery.inputs(revision)["LOAD_ZIP"]
                self.assertEqual((row["name"], row["artifact"]), (name, artifact))
        for bad in ("", RC11[:8], RC11 + "\n", RC11[:8] + "0" * 32, "0" * 40,
                    # RC6 predates outcome collection.
                    "1b9c934e3ff6c9e254e7c1298dfc3da834aabbc7"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                recovery.inputs(bad)

    def test_wrong_archive_record(self):
        with TemporaryDirectory() as tmp:
            source = recovery.BASE / RC11[:8]
            copy = Path(tmp) / RC11[:8]
            for path in ("dotnet.json", "load/dotnet.json", "interop/SHA256SUMS"):
                (copy / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / path, copy / path)
            index = (source / "archives.csv").read_text()
            row = recovery.inputs(RC11)["LOAD_ZIP"]
            with patch.object(recovery, "BASE", Path(tmp)):
                for field, bad in (("artifact", "unknown"), ("bytes", "0"), ("sha256", "abc")):
                    (copy / "archives.csv").write_text(index.replace(row[field], bad))
                    with self.subTest(field=field), self.assertRaises(ValueError):
                        recovery.inputs(RC11)

    def test_guest_rechecks_both_files_and_preserves_writer(self):
        with TemporaryDirectory() as tmp:
            results = Path(tmp)
            archive, nginx = results / "app.zip", results / "nginx"
            target, row, digest = recovery.select(recovery.RC10)
            archive.write_bytes(bytes(int(row["bytes"])))
            nginx.write_bytes(b"unexpected")
            with self.assertRaisesRegex(ValueError, "archive"):
                recovery.prepare(recovery.RC10, archive, nginx, results)
            with patch.object(recovery.edge, "fingerprint", return_value=target.digest):
                with self.assertRaisesRegex(ValueError, "nginx"):
                    recovery.prepare(recovery.RC10, archive, nginx, results)
            self.assertFalse((results / "records").exists())
            with patch.object(recovery.edge, "fingerprint", side_effect=[target.digest, digest]):
                recovery.prepare(recovery.RC10, archive, nginx, results)
            records = results / "records"
            self.assertEqual((records / "dotnet.json").read_bytes(), target.kit.read_bytes())
            self.assertEqual(json.loads((records / "load/dotnet.json").read_bytes()), target.record)
            self.assertEqual(target.record["probe_revision"], recovery.WRITER)
            self.assertEqual(json.loads((results / "archive.json").read_bytes()), row)
            with (records / "archives.csv").open() as file:
                self.assertEqual(list(csv.DictReader(file)), [dict(row, name="load-dotnet.zip")])

    def test_guest_profiles_and_raw_exit(self):
        # Exercise the guest's workload selection, limits and result handling.
        # Replace the cgroup filesystem with an ordinary directory and stub the observer.
        guest = Path(__file__).with_name("recovery.sh").read_text()
        commands = guest[guest.index('case "$WORKLOAD" in'):].replace("/sys/fs/cgroup", "$RESULTS")
        stub = """
REVISION=library NGINX=nginx LOAD_ZIP=load.zip
dotnet() { :; }
sha256sum() { :; }
mktemp() { echo "$RESULTS"; }
rmdir() { :; }
prlimit() {
    echo "$DOTNET_PROCESSOR_COUNT $DOTNET_GCHeapHardLimit $*"
    return "$CODE"
}
"""
        for workload, code, expected, args in (
            ("recovery", 0, 0, "level.repeat"),
            ("recovery", 1, 1, "--cadence-seconds 30"),
            ("waiter", 0, 0, "resources.waiter"),
            ("waiter", 2, 2, "waiter.json"),
            ("half", 3, 0, "--rate 100"),
            ("mixed", 3, 0, "--rate 200"),
            ("mixed", 0, 1, "--local-resources"),
            ("half", 1, 1, "--local-resources"),
            ("half", 2, 1, "--local-resources"),
        ):
            with self.subTest(workload=workload, code=code), TemporaryDirectory() as tmp:
                folder = Path(tmp)
                (folder / "cpuset.cpus.effective").write_text("0-3")
                result = subprocess.run(["bash", "-euc", stub + commands], capture_output=True, text=True,
                                        env=dict(RESULTS=tmp, WORKLOAD=workload, CODE=str(code)))
                self.assertEqual(result.returncode, expected, result.stderr)
                self.assertIn("4 0x6000000 --nofile=512:512 python3 -B tools/netns.py", result.stdout)
                self.assertIn(args, result.stdout)
                for name, value in (("cpu.max", "400000 100000"), ("memory.max", "536870912"),
                                    ("memory.swap.max", "0"), ("exit.txt", str(code))):
                    self.assertEqual((folder / name).read_text().strip(), value)
