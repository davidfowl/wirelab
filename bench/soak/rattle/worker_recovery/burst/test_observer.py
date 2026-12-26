"""Synthetic Linux counters and clocks for the burst observer."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from bench.soak.rattle.worker_recovery.burst import observer


class Sampler(TestCase):
    def test_peak_clocks_and_falling_high_water(self):
        stop = Mock()
        stop.wait.side_effect = [False, True]
        samples = [(20, 90, 140), (38,), (71, 81, 210), (60,), (30, 55, 150), (60,)]
        with (patch.object(observer, "_read", side_effect=samples),
              patch.object(observer, "monotonic_ns", side_effect=[100, 105, 106, 117, 122, 130, 131]),
              patch.object(observer, "thread_time_ns", side_effect=[10, 16])):
            row = observer._sample(1, 4, Event(), stop)
        self.assertEqual(row, dict(period=4, samples=3, rss_kib=71, hwm_kib=90, rollup_kib=60,
                                   virtual_kib=210, rss_ns=17, rollup_ns=22, span_ns=31,
                                   gap_ns=16, observer_cpu_ns=6))

    def test_missing_and_malformed_fields(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "status"
            path.write_bytes(b"VmSize: 201 kB\nVmRSS: 17 kB\n")
            self.assertEqual(observer._read(path, b"VmRSS", b"VmSize"), (17, 201))
            for malformed in (b"", b"VmRSS: 17 B", b"VmRSS: -1 kB", b"VmRSS: invalid"):
                path.write_bytes(malformed)
                with self.assertRaises(ValueError):
                    observer._read(path, b"VmRSS")

    def test_worker_errors(self):
        sampler = observer.Observe()
        with patch.object(observer, "_read", side_effect=OSError("initial")):
            with self.assertRaisesRegex(OSError, "initial"), sampler(1, 0, None):
                self.fail("traffic started before first sample")
        with patch.object(observer, "_read", side_effect=[(1, 2, 3), (4,), OSError("later")]):
            with self.assertRaisesRegex(OSError, "later"), sampler(1, 1, None):
                pass
        self.assertEqual(sampler.rows, [])

    def test_one_row_per_successful_period(self):
        sampler = observer.Observe()

        def read(path, *fields):
            return (1, 2, 3) if path.name == "status" else (4,)

        with patch.object(observer, "_read", side_effect=read):
            for period in range(2):
                with sampler(1, period, None):
                    pass
            with self.assertRaisesRegex(ValueError, "traffic"), sampler(1, 2, None):
                raise ValueError("traffic")
        self.assertEqual([row["period"] for row in sampler.rows], [0, 1])
        for row in sampler.rows:
            self.assertGreaterEqual(row["samples"], 2)
            self.assertLessEqual(row["gap_ns"], row["span_ns"])
