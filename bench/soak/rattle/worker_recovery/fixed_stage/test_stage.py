"""Deliberate changes to the native upload, credit and mapping records."""
from copy import deepcopy
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

from . import controls, source
from .capture import HERE, pins


class Rule(TestCase):
    def test_scope(self):
        with TemporaryDirectory() as tmp:
            source.prepare(Path(tmp))

    def test_lean_rejects_early_reservation(self):
        text = (HERE / "Stage.lean").read_text()
        earlier = text.replace("16384 ≤ used then", "16383 ≤ used then")
        self.assertNotEqual(text, earlier)
        proc = subprocess.run(["lean", "-DwarningAsError=true", "--stdin"],
                              text=True, input=earlier, capture_output=True, timeout=90)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("counterexample", proc.stdout)

    def test_wrong_offer(self):
        controls.prove([(300000, 16384, [8192, 8192], [8192, 16384])])
        with self.assertRaisesRegex(ValueError, "fixed read widths"):
            controls.prove([(300000, 16384, [8192, 8192], [8192, 8192])])


class Recorded(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hashes = pins()
        cls.folder = HERE / "controls"
        cls.cases = dict(zip(controls.CASES,
                             controls.records(cls.folder / "stage-trace.jsonl"), strict=True))

    def setUp(self):
        self.case = ("fixed", 16384, 300000)
        self.row = deepcopy(self.cases[self.case])

    def check(self):
        return controls.trace(self.row, "stage", self.hashes["stage"], self.case)

    def test_cuts(self):
        self.assertEqual(len(self.check()), 3)
        self.row["reads"][2][1] -= 1
        with self.assertRaisesRegex(ValueError, "pause or successor"):
            self.check()

    def test_held(self):
        for key in ("again", "held", "released"):
            row = self.row.copy()
            self.row[key] += 1
            with self.assertRaisesRegex(ValueError, "paused charge|second pause"):
                self.check()
            self.row = row

    def test_stale(self):
        self.row["sha256"] = self.hashes["guarded"]
        with self.assertRaisesRegex(ValueError, "upload identity"):
            self.check()

    def test_body(self):
        self.row["result"] = "300000 0"
        with self.assertRaisesRegex(ValueError, "body"):
            self.check()

    def test_shared_map(self):
        unit = next(r for r in self.row["maps"] if r[2] == 524288)
        unit[0] += len(controls.paused.credit.FREE)
        with self.assertRaisesRegex(ValueError, "first shared map"):
            self.check()

    def test_unrelated_mapping_is_outside_the_claim(self):
        before = self.check()
        other = next(r for r in self.row["maps"] if r[1] == "mmap" and r[2] != 524288)
        other[2] += 1
        self.assertEqual(self.check(), before)

    def test_extra_map(self):
        unit = next(r for r in self.row["maps"] if r[2] == 524288)
        self.row["maps"].append(unit)
        with self.assertRaisesRegex(ValueError, "first shared map"):
            self.check()

    def test_small_grant(self):
        self.case = ("fixed", 16384, 262143)
        self.row = deepcopy(self.cases[self.case])
        unit = next(r for r in self.row["maps"] if r[2] == 524288)
        unit[0] = self.row["reads"][0][1] + 16384
        with self.assertRaisesRegex(ValueError, "park mapping"):
            self.check()

    def test_delayed(self):
        # The old schedule must fail even under the new digest.
        earlier = controls.records(self.folder / "guarded-trace.jsonl")
        self.row = dict(earlier[1], sha256=self.hashes["stage"], arm="stage")
        with self.assertRaisesRegex(ValueError, "first shared map"):
            self.check()

    def test_guard_release_size(self):
        earlier = controls.previous
        old, = controls.records(Path(earlier.__file__).parent / "controls" / "waits.jsonl")
        with self.assertRaisesRegex(ValueError, "expected one full unmap"):
            controls.verify_waits(dict(old, sha256=self.hashes["stage"]), self.hashes["stage"])
