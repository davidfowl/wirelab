import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .capture import attribute
from .maps import classify
from .report import ARCHIVE, read, validate


class LedgerTests(unittest.TestCase):
    def row(self, arm):
        return next(row for row in map(json.loads, ARCHIVE.read_text().splitlines()) if row["arm"] == arm)

    def test_archive(self):
        self.assertEqual(len(list(read(ARCHIVE))), 40)

    def test_incomplete_and_reordered(self):
        lines = ARCHIVE.read_text().splitlines()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows"
            for data in (lines[:-1], list(reversed(lines)), lines + lines[:1]):
                path.write_text("\n".join(data))
                with self.assertRaises(ValueError):
                    list(read(path))

    def test_partition(self):
        row = self.row("stock")
        row["parts"]["other"] += 1
        with self.assertRaisesRegex(ValueError, "partition"):
            validate(row)

    def test_controls(self):
        row = self.row("gcFirst")
        row["readings"][-1]["counters"]["gen0"] += 1
        with self.assertRaisesRegex(ValueError, "GC during trim"):
            validate(row)
        row = self.row("oneArena")
        row["readings"][0]["arenaMaps"] += 1
        with self.assertRaisesRegex(ValueError, "one arena"):
            validate(row)
        row = self.row("observer")
        row["readings"][0]["counters"]["fordblks"] += 1
        with self.assertRaisesRegex(ValueError, "allocator"):
            validate(row)

    def test_sparse_ranges(self):
        part = dict(i=0, threads=0, gc=4096, gcFree=4096, handles=0, gcBook=0, gcUnion=8192)
        info = dict(overlaps=[part], serverGC=True, heaps=1, threads=0, buffers={})
        result = attribute([(0, 12288)], [("other", 6)], info)
        self.assertEqual(result["parts"]["gcMixed"], 2)
        self.assertEqual(result["parts"]["other"], 4)
        self.assertEqual(result["uncertain"], 4)
        part["gcUnion"] = 4096
        with self.assertRaisesRegex(ValueError, "overlapping"):
            attribute([(0, 12288)], [("other", 6)], info)

    def test_shape(self):
        lines = ["1000-2000 rw-p 0 00:00 0 [heap]", "Pss: 4 kB",
                 "4000000-4001000 rw-p 0 00:00 0", "Pss: 4 kB",
                 "4001000-8000000 ---p 0 00:00 0", "Pss: 0 kB"]
        self.assertEqual(classify(lines)[1], [("mainHeap", 4), ("arenaShape", 4), ("other", 0)])
        lines[-2] = lines[-2].replace("8000000", "8001000")
        self.assertEqual(classify(lines)[1][1], ("other", 4))
