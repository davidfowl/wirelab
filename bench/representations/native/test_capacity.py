"""Reconstruct the capacity observations in finite role-specific probes."""
import csv
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from . import capacity as cap
from .capacity_build import build, instrument

HERE = Path(__file__).resolve().parent


class CapacityTests(unittest.TestCase):
    def test_shapes(self):
        for study in cap.BUILDS:
            with self.subTest(study=study), TemporaryDirectory() as tmp:
                work = Path(tmp)
                src = work / "src/rattle"
                shutil.copytree(build.ROOT / "src/rattle/src", src / "src")
                instrument(work, study != "baseline", study=study)
                main = (src / "examples/hello.rs").read_text()
                self.assertIn("serve_transport_endpoints(peer, endpoints)", main)
                self.assertNotIn("Server::bind", main)
                self.assertEqual(main.count(".fixed_text("), 1)
                message = (src / "src/message.rs").read_text()
                self.assertEqual(message.count('eprintln!("line '), 1)
                self.assertEqual('eprintln!("name ' in message, study == "storage")
                self.assertEqual('eprintln!("move ' in message, study == "lifetime")

    def test_recorded_measurements(self):
        compat = self.measurements("compat-capacity.csv", "rust")
        native = self.measurements("native-capacity.csv", "native")
        for before, after in zip(compat, native, strict=True):
            for key in cap.COLUMNS:
                if key not in ("engine", "selected_capacity", "trailer_capacity"):
                    self.assertEqual(before[key], after[key], key)

    def measurements(self, path, engine):
        with (HERE / path).open() as stream:
            reader = csv.DictReader(stream)
            self.assertEqual(reader.fieldnames, cap.COLUMNS)
            rows = list(reader)
        expected = [(case, str(width), build) for case in cap.CASES
                    for width in cap.WIDTHS for build in cap.BUILDS]
        self.assertEqual(expected, [(r["case"], r["width"], r["build"]) for r in rows])
        signatures = {}
        for row in rows:
            case, width, study = row["case"], int(row["width"]), row["build"]
            self.assertEqual(row["engine"], engine)
            self.assertEqual(signatures.setdefault(case, row["signature"]), row["signature"])
            self.assertRegex(row["signature"], "^[a-f0-9]{16}$")
            _, selected, trailers = cap.CASES[case]
            minimum = 8 if engine == "native" else 0
            self.assertEqual(sum(max(minimum, n) for n in selected), int(row["selected_capacity"]))
            values = [line.split(b": ", 1)[1] for line in (trailers or b"").splitlines()]
            self.assertEqual(sum(max(minimum, len(v)) for v in values), int(row["trailer_capacity"]))
            self.assertEqual(int(row["fixed_descriptor"]), 56 if study == "fragments" else 0)
            self.assertEqual(int(row["name_inline"]), 32 if study == "storage" else 0)
            if width == 8192 and study == "storage":
                self.assertEqual(row["head_copied"], "0")
                self.assertEqual(row["head_capacity"], "0")
                self.assertEqual(row["long_capacity"], "512" if case == "long_name" else "0")
            if width == 1 and case == "wide":
                self.assertEqual(row["head_capacity"], "8192")
            if cap.CASES[case][2] is not None:
                self.assertEqual(row["chunk_capacity"], "8")
                self.assertEqual(row["moved_capacity"], "8" if study == "lifetime" else "0")
        return rows

    def test_ownership_controls(self):
        events = "line 17 17\nline 17 17\nline 0 17\n"
        self.assertEqual(cap.decode("small", "baseline", 8192, events)[:2], (34, 17))
        for bad in (events.replace("17 17", "0 0"), events.replace("17 17", "17 12"),
                    events.replace("0 17", "0 0"), events + "slot 0 0\n"):
            with self.assertRaises(ValueError):
                cap.decode("small", "baseline", 8192, bad)
        with self.assertRaises(ValueError):
            cap.decode("small", "storage", 8192, events)
        with self.assertRaises(ValueError):
            cap.decode("small", "storage", 1, "line 0 0\nline 0 0\nname 32 0\nline 0 0\n")

    def test_trailer_transfer(self):
        prefix = ("line 17 17\nline 12 17\nline 12 17\nline 26 34\nline 22 34\nline 17 34\n"
                  "line 0 34\nslot 3 3\nslot 3 3\nchunk 3 8\nchunk 0 8\n")
        suffix = "move 1 8\nline 11 16\nline 0 16\nbody 3 8\ntrailer 3 3\n"
        self.assertEqual(cap.decode("note", "lifetime", 8192, prefix + suffix)[7:11], (8, 11, 16, 3))
        for bad in (suffix.replace("move 1 8", "move 1 16"), suffix.replace("body 3 8", "body 2 8"),
                    suffix.replace("trailer 3 3", "trailer 3 2")):
            with self.assertRaises(ValueError):
                cap.decode("note", "lifetime", 8192, prefix + bad)
