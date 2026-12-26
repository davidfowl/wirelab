"""Exercise the capture lifecycle with disposable binaries and a fake driver."""
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import capture


HEADER = (b"server,trial,lanes,warmup,requests,wall_ns,cpu_ns,cpu_us_per_request,"
          b"cpu_pct_one_core,idle_kib,warm_kib,end_kib,peak_kib,hwm_kib,rps,p50_us,p99_us\n")
METRICS = b",1,1,64,64,1280000,640000,10.0,50.0,400,500,450,550,550,50000,10.0,30.0\n"
PARTIAL = HEADER + b"C#" + METRICS
COMPLETE = PARTIAL + b"Blood" + METRICS + b"Rattle" + METRICS


class Capture(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.folder = root / "runs" / "same-id"
        self.args = SimpleNamespace(lanes=1, trials=1, rounds=1, warmup=1,
                                    go_origin=None, nginx=None, note="test capture")
        store = root / "comparison/boundary"
        cs = store / "csharp/bin/Release/net11.0"
        self.library = cs / "Http11.dll"
        native = root / "src/rattle/bazel-bin/store"
        for binary in (cs / "Store.dll", self.library, store / "blood/store",
                       native, native.with_suffix(".verdict")):
            binary.parent.mkdir(parents=True, exist_ok=True)
            binary.write_bytes(b"original")

        # Only the temporary files, CSV validation and manifest writes are real.
        self.enterContext(patch.multiple(capture, ROOT=root, STORE=store))
        self.files = root / "system"
        self.files.mkdir()
        self.enterContext(patch.object(capture, "cpu_model", return_value="Example CPU"))
        self.enterContext(patch.object(capture, "cpu_group", return_value=self.files))
        self.enterContext(patch.object(capture, "revision", return_value="a" * 40))
        self.enterContext(patch.object(capture, "text", return_value="11.0.1"))
        self.enterContext(patch.object(capture, "os")).sched_getaffinity.return_value = {0}
        capture.os.getenv.return_value = None
        platform = self.enterContext(patch.object(capture, "platform"))
        for name in ("system", "release", "machine", "python_version"):
            getattr(platform, name).return_value = "test"
        self.run_driver = self.enterContext(patch.object(capture.subprocess, "run"))

    def run_capture(self, data, code=0, error=b"", change_library=False):
        def driver(command, *, cwd, stdout, stderr):
            self.assertEqual(self.manifest()["status"], "running")
            stdout.write(data)
            stderr.write(error)
            if change_library:
                self.library.write_bytes(b"changed")
            return subprocess.CompletedProcess(command, code)

        self.run_driver.side_effect = driver
        capture.capture(self.folder, self.args)

    def manifest(self):
        return json.loads((self.folder / "manifest.json").read_text())

    def check_failed(self, data, exit_code, error):
        record = self.manifest()
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["exit"], exit_code)
        self.assertEqual(record["reason"], str(error))
        self.assertEqual((self.folder / "trials.csv").read_bytes(), data)
        self.assertEqual(record["sha256"], hashlib.sha256(data).hexdigest())

    def test_existing_id_preserves_first_run(self):
        self.run_capture(COMPLETE)
        self.assertEqual(self.manifest()["status"], "complete")
        self.assertFalse((self.folder / "stderr.log").exists())
        original = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        with self.assertRaises(FileExistsError):
            self.run_capture(PARTIAL, code=1)
        self.run_driver.assert_called_once()
        self.assertEqual({p.name: p.read_bytes() for p in self.folder.iterdir()}, original)

    def test_driver_failure_keeps_partial_data_and_log(self):
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            self.run_capture(PARTIAL, code=7, error=b"driver stopped\n")
        self.check_failed(PARTIAL, 7, failure.exception)
        self.assertEqual((self.folder / "stderr.log").read_bytes(), b"driver stopped\n")

    def test_zero_exit_cannot_hide_missing_server(self):
        with self.assertRaisesRegex(ValueError, "Blood") as failure:
            self.run_capture(PARTIAL)
        self.check_failed(PARTIAL, 0, failure.exception)

    def test_replaced_library_invalidates_complete_data(self):
        with self.assertRaisesRegex(ValueError, "binary identity") as failure:
            self.run_capture(COMPLETE, change_library=True)
        self.check_failed(COMPLETE, 0, failure.exception)
        self.assertEqual(self.manifest()["binaries"]["Http11.dll"], hashlib.sha256(b"original").hexdigest())

    def test_optional_linux_cpu_files(self):
        source = self.files / "cpu.stat"
        self.assertIsNone(capture.quota_limit(self.files))
        self.assertIsNone(capture.quota_counters(self.files))
        self.assertIsNone(capture.quota_counters(None))
        (self.files / "cpu.max").write_text("400000 100000\n")
        self.assertEqual(capture.quota_limit(self.files), "400000 100000")
        source.write_text("usage_usec 100\nnr_periods 12\nnr_throttled 3\nthrottled_usec 50\n")
        self.assertEqual(capture.quota_counters(self.files),
                         dict(nr_periods=12, nr_throttled=3, throttled_usec=50))
        source.write_text("usage_usec 100\n")
        self.assertIsNone(capture.quota_counters(self.files))

    def test_failure_keeps_cpu_snapshots(self):
        snapshots = [dict(nr_periods=n, nr_throttled=0, throttled_usec=0) for n in (20, 30)]
        with patch.object(capture, "quota_counters", side_effect=snapshots):
            with self.assertRaises(subprocess.CalledProcessError):
                self.run_capture(PARTIAL, code=1)
        host = self.manifest()["host"]
        self.assertEqual([host["cpu_before"], host["cpu_after"]], snapshots)


class LinuxHost(unittest.TestCase):
    def test_cpu_model(self):
        with patch.object(Path, "read_text", return_value="processor : 0\nmodel name\t: Example CPU\n"):
            self.assertEqual(capture.cpu_model(), "Example CPU")
        with patch.object(Path, "read_text", side_effect=OSError):
            self.assertIsNone(capture.cpu_model())

    def test_group_in_process_namespace(self):
        root = Path("/sys/fs/cgroup")
        for entry, expected in (("0::/", root), ("0::/slice/job", root / "slice/job"),
                                ("0::/../outside", None), ("1:cpu:/", None)):
            with self.subTest(entry=entry), patch.object(Path, "read_text", return_value=entry):
                self.assertEqual(capture.cpu_group(), expected)
