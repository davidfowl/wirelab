"""Verify the scored outcomes, including cases whose reply count is right."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from . import full, skew, model


HERE = Path(__file__).parent
FIRST = "d2299ad836045607303fbe5cba48b714c5be37fe17f6992a44a550683c62804e"
FIXED = "49aa786373de12926124b8e7823fddd2fb2b9d45991343fae69373d9e6156ddb"


def rows(filename):
    return list(map(json.loads, (HERE / filename).read_text().splitlines()))


def score(check, records, *args):
    with redirect_stdout(StringIO()):
        return check(map(json.dumps, records), *args)


class Checks(unittest.TestCase):
    def test_rank_and_deadline(self):
        samples = []
        for prefix, digest in (("", FIRST), ("fixed-", FIXED)):
            for reverse, suffix in ((False, ""), (True, "-reverse")):
                records = rows(prefix+"full"+suffix+".jsonl")
                self.assertEqual(score(full.replay, records, digest, reverse), 0)
                samples.extend(records)
        self.assertEqual(model.ranks(samples), [True]*48)

    def test_younger_peer(self):
        records = rows("fixed-full.jsonl")
        records[4]["closed"] = [1]
        self.assertEqual(score(full.replay, records, FIXED, False), 1)

    def test_boundary(self):
        records = rows("fixed-full.jsonl")
        stamps = records[4]["stamps"]
        stamps[0][2] = stamps[0][0] + 1_000_000_000
        self.assertEqual(score(full.replay, records, FIXED, False), 1)

    def test_protected_request(self):
        for prefix, digest in (("", FIRST), ("fixed-", FIXED)):
            records = rows(prefix+"skew.jsonl")
            self.assertEqual(score(skew.replay, records, digest), 0)
            records[-1]["closed"] = [0]
            self.assertEqual(score(skew.replay, records, digest), 1)

    def test_missing_original(self):
        records = rows("fixed-skew.jsonl")
        records[-1]["checks"].pop()
        self.assertEqual(score(skew.replay, records, FIXED), 1)

    def test_spare_must_be_measured(self):
        records = rows("fixed-skew.jsonl")
        records[0]["occupancy"][0] += 1
        with self.assertRaisesRegex(ValueError, "pressure"):
            score(skew.replay, records, FIXED)

    def test_bounded_variants(self):
        samples = []
        for name, pin, directions in (
            ("balanced", "646b95a3329e672c9863caa0d79e9d857ee78cf974eac187c23c4935ea338d3b", (False, True)),
            ("delayed", "ed1740eb98a6c2a58303b71b8d39368897952c6f8306eb855f070289b41313e5", (False, True)),
            ("small", "4b15c6452a0141f76af07b953414a00d64f736a7ce5c1a8c6658984abbcd5dd6", (False, True)),
            ("guarded", "8441c0f6749a250b670dde0af957c5645e9aac6c3956f342fa042ba623d38f8c", (False, True)),
        ):
            self.assertEqual(score(skew.replay, rows(name+"-skew.jsonl"), pin), 0)
            for reverse in directions:
                suffix = "-reverse" if reverse else ""
                records = rows(name+"-full"+suffix+".jsonl")
                self.assertEqual(score(full.replay, records, pin, reverse), 0)
                samples.extend(records)
        self.assertEqual(model.ranks(samples), [True]*96)

    def test_call_summary(self):
        from .calls import summary
        data = ["calls errors syscall", " 4 1 recvfrom", "2 sendmsg", "6 1 total"]
        self.assertEqual(summary(data), {"recvfrom": [4, 1], "sendmsg": [2, 0]})
        with self.assertRaisesRegex(ValueError, "incomplete"):
            summary(data[1:2] + data[-1:])
        with self.assertRaisesRegex(ValueError, "unexpected"):
            summary(data + data)

    def test_libc_probe_requires_capability(self):
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as directory:
            target = Path(directory) / "store"
            run = subprocess.run([sys.executable, "-B", "-m", __package__ + ".build",
                                  str(target), "--probe-libc"],
                                 capture_output=True, text=True, timeout=90)
            self.assertFalse(target.exists())
            self.assertNotEqual(run.returncode, 0)
            log = run.stderr + run.stdout
            self.assertIn("package does not declare capability `.Ffi`", log)
            self.assertIn("wire.head_read", log)

    def test_burst_capacity(self):
        from .burst import bounds, measure
        self.assertEqual(bounds(16_241_097, 50_000_000, 100_000_000), [7, 10])
        self.assertEqual(bounds(16_241_097, 50_000_000, 0), [0, 4])
        row = rows("balanced-full.jsonl")[-1]
        self.assertEqual(measure(row)[1], 0)
        row["stamps"][0][2] = row["stamps"][0][0] + 1_000_000_000
        self.assertEqual(measure(row)[1], 1)
        row["closed"][-1] += 1
        with self.assertRaisesRegex(ValueError, "identity"):
            measure(row)
