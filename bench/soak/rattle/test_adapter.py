"""Offline controls for the opt-in native soak lane."""
import asyncio
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bench.soak import run


class Adapter(TestCase):
    def test_publication(self):
        with TemporaryDirectory() as folder:
            binary = Path(folder) / "soak"
            verdict = binary.with_suffix(".verdict")
            with patch.dict(run.SERVERS, Rattle=[str(binary)]):
                binary.write_bytes(b"adapter")
                binary.chmod(0o700)
                with self.assertRaises(FileNotFoundError):
                    run.require_native()
                for executable, checked in ((b"adapter", b"old"), (b"", b"")):
                    binary.write_bytes(executable)
                    verdict.write_bytes(checked)
                    with self.assertRaises(ValueError):
                        run.require_native()
                binary.write_bytes(b"adapter")
                verdict.write_bytes(b"adapter")
                self.assertEqual(run.require_native(), sha256(b"adapter").hexdigest())
                binary.chmod(0o600)
                with self.assertRaises(ValueError):
                    run.require_native()

    def test_limits(self):
        self.assertEqual(run.DEFAULT_SERVERS, ("C#", "Blood"))
        self.assertEqual(run.PLAN_KIB["Rattle"](3000), 3000 + 64 * 1024)
        self.assertEqual(run.POOL_THREADS["Rattle"], 0)

    def test_only_successes_count(self):
        traffic = run.Traffic(1, 0)

        async def attempt():
            # One rejected upload followed by one checked download.
            with (patch.object(traffic.random, "random", side_effect=[.9, .3, .8]),
                  patch.object(run.Peer, "upload", side_effect=run.Refused),
                  patch.object(run.Peer, "get"),
                  patch.object(run, "time") as timer):
                timer.monotonic.side_effect = [1, 2, 3]
                await traffic.steady(3)

        asyncio.run(attempt())
        self.assertEqual(traffic.completed, [1])
        self.assertEqual((traffic.served, traffic.refused), (1, 1))

    def test_progress_and_failed_shutdown(self):
        # A success marker alone must not hide a failed process.
        settled = dict(free=run.BUDGET, threads=2, sockets=1)

        async def traffic(instance, seconds):
            instance.small.append(.001)
            instance.completed = [100] * (run.STEADY - 1) + [0]
            instance.served = sum(instance.completed)

        with (patch.object(run, "require_native") as verify,
              patch.object(run.subprocess, "Popen") as start,
              patch.object(run, "ask", return_value=b""),
              patch.object(run, "memory", return_value=3000),
              patch.object(run, "quiet", return_value=settled),
              patch.object(run.Traffic, "run", traffic),
              patch.object(run, "process_clock") as clock,
              patch.object(run.time, "process_time_ns", side_effect=[10, 13]),
              patch.object(run.time, "monotonic_ns", side_effect=[100, 120])):
            child = start.return_value
            child.communicate.return_value = ("stopped\n", None)
            child.returncode = 1
            clock.return_value.side_effect = [5, 12]
            rows, missed = run.soak("Rattle", 1, 1, lambda row: None, resources=True)
            verify.assert_called_once()
            clock.assert_called_once_with(child.pid)
            self.assertEqual(missed, ["period 0: missing steady client progress",
                                      "the server did not stop cleanly"])
            self.assertEqual(rows[0]["steady_min"], 0)
            self.assertEqual(rows[0]["steady_max"], 100)
            self.assertEqual(rows[0]["active_ns"], 20)
            self.assertEqual(rows[0]["server_cpu_ns"], 7)
            self.assertEqual(rows[0]["client_cpu_ns"], 3)
