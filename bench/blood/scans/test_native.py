"""Reject incomplete native results even when the runner reports success."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bench.blood.scans.native import cases, check_snapshot


class NativeChecks(unittest.TestCase):
    def test_probe_inputs_and_counts(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = cases(root)
            self.assertEqual(source.count("pub fn bench_"), 5)
            self.assertNotIn("@TARGET@", source)
            self.assertNotIn("bench_split", source)
            checks = (root / "sums.tsv").read_text().splitlines()
            self.assertEqual(set(checks), {"bench_short\t6", "bench_long\t4096",
                             "bench_early\t4096", "bench_late\t4096", "bench_dense\t4096"})
            rows = [dict(name="wire." + name, ck=int(size), ips=10, batch_ns=[100, 100])
                    for name, size in (line.split() for line in checks)]
            snapshot = root / "snapshot.jsonl"
            snapshot.write_text(json.dumps(dict(rows=rows)))
            check_snapshot(snapshot, 2)
            for wrong in [rows[1:], rows + [rows[0]], [dict(rows[0], ck=0)] + rows[1:],
                          [dict(rows[0], batch_ns=[100])] + rows[1:]]:
                snapshot.write_text(json.dumps(dict(rows=wrong)))
                with self.assertRaises(ValueError):
                    check_snapshot(snapshot, 2)


if __name__ == "__main__":
    unittest.main()
