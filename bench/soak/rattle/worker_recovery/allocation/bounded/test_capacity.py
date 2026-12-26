"""Offline controls for the bounded body capacity measurements."""
from unittest import TestCase

from bench.soak import run
from .capacity import BUILDS, PREFIXES, SIZES, check_bounded, check_capacity, check_prefixes, checksums, timed_digests


class Capacity(TestCase):
    def setUp(self):
        self.timed = {"a" * 64, "b" * 64, "c" * 64}
        self.rows = []
        for index, build in enumerate(BUILDS):
            for size in SIZES:
                for work in ("fixed", "chunks"):
                    charge = size if work == "fixed" else run.LARGEST
                    capacity = size
                    if size and work == "chunks":
                        capacity = charge if build == "first" else max(8, size)
                    self.rows.append(dict(build=build, sha256=str(index) * 64, work=work, size=size,
                                          checksum=checksums()[size], charge=charge, capacity=capacity))

    def test_complete_table(self):
        check_capacity(self.rows, self.timed)
        self.assertLessEqual(4 * len(SIZES) + 1, 100)
        with self.assertRaises(ValueError):
            check_capacity(self.rows[:-1], self.timed)
        with self.assertRaisesRegex(ValueError, "capacity order"):
            check_capacity(self.rows[1:] + self.rows[:1], self.timed)

    def test_build_identity(self):
        with self.assertRaisesRegex(ValueError, "timed binary"):
            check_capacity(self.rows, self.timed | {self.rows[-1]["sha256"]})
        self.rows[0]["sha256"] = "d" * 64
        with self.assertRaisesRegex(ValueError, "adapter changed"):
            check_capacity(self.rows, self.timed)
        for row in self.rows:
            if row["build"] == "baseline":
                row["sha256"] = self.rows[-1]["sha256"]
        with self.assertRaisesRegex(ValueError, "same adapter"):
            check_capacity(self.rows, self.timed)

    def test_timed_identity(self):
        rows = [dict(build=name, sha256=digest) for name, digest in zip(BUILDS, sorted(self.timed))]
        self.assertEqual(set(timed_digests(rows * 2).values()), self.timed)
        with self.assertRaisesRegex(ValueError, "timed binary changed"):
            timed_digests([*rows, dict(rows[0], sha256=rows[1]["sha256"])])
        with self.assertRaisesRegex(ValueError, "missing timed comparison"):
            timed_digests(rows[:-1])

    def test_driver_pattern(self):
        for size in (0, 1, 8193, 65_536):
            self.assertEqual(checksums()[size], run.checksum(run.PATTERN[1:size + 1]))

    def test_wrong_upload(self):
        for key in ("checksum", "charge"):
            wrong = dict(self.rows[-1])
            wrong[key] += 1
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "upload identity"):
                check_capacity([*self.rows[:-1], wrong], self.timed)

    def test_different_segmentations(self):
        # Nine bytes may arrive at once or as eight followed by one.
        check_bounded("chunks", 9, 9)
        check_bounded("chunks", 9, 16)
        check_bounded("chunks", run.LARGEST - 1, run.LARGEST)
        with self.assertRaisesRegex(ValueError, "minimum target"):
            check_bounded("chunks", 1, 1)

    def test_exact_capacity_assumption(self):
        for work, size, observed in (("fixed", 1, 8), ("chunks", 0, 8), ("chunks", 9, 17),
                                     ("chunks", 1, run.LARGEST), ("chunks", run.LARGEST, run.LARGEST + 1)):
            with self.subTest(work=work, size=size), self.assertRaisesRegex(ValueError, "allocator rounding"):
                check_bounded(work, size, observed)

    def test_tiny_policy_swap(self):
        for row in self.rows:
            if row["work"] == "chunks" and row["size"] == 1 and row["build"] == "first":
                row["capacity"] = 8
        with self.assertRaisesRegex(ValueError, "first-slice capacity"):
            check_capacity(self.rows, self.timed)

    def test_prefix_oracle(self):
        # A nine-byte capacity is legal for a single nine-byte slice.
        # For nine one-byte chunks the ninth byte must double eight to sixteen.
        adapters = check_capacity(self.rows, self.timed)
        rows = []
        for build in BUILDS:
            for size in PREFIXES:
                for work in ("fixed", "chunks"):
                    charge = size if work == "fixed" else run.LARGEST
                    capacity = size
                    if size and work == "chunks":
                        capacity = charge if build == "first" else max(8, 1 << (size - 1).bit_length())
                    rows.append(dict(build=build, sha256=adapters[build], work=work, size=size,
                                     checksum=checksums()[size], charge=charge, capacity=capacity))
        self.assertLessEqual(4 * len(PREFIXES) + 1, 100)
        check_prefixes(rows, self.timed, adapters)
        with self.assertRaisesRegex(ValueError, "different diagnostic"):
            check_prefixes(rows, self.timed, dict(adapters, first="f" * 64))
        next(row for row in rows if (row["build"], row["work"], row["size"]) ==
             ("bounded", "chunks", 9))["capacity"] = 9
        check_capacity(rows, self.timed, sizes=PREFIXES)
        with self.assertRaisesRegex(ValueError, "Lean prefix"):
            check_prefixes(iter(rows), self.timed, adapters)
