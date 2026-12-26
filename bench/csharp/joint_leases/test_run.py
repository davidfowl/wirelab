from pathlib import Path
import json
import tempfile
import unittest

from .run import HERE, claims, compare, prove, replay


class JointReplay(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "results.csv"
        self.source = (HERE / "results.csv").read_text()

    def alter(self, step, **values):
        rows = self.source.splitlines()
        header = rows[0].split(",")
        i = next(i for i, row in enumerate(rows) if row.startswith(f"0,{step},"))
        fields = rows[i].split(",")
        for name, value in values.items():
            fields[header.index(name)] = str(value)
        rows[i] = ",".join(fields)
        self.file.write_text("\n".join(rows))
        return list(claims(self.file))[i-1]

    def test_baseline(self):
        replay(HERE)

    def test_swapped_digests(self):
        manifest = json.loads((HERE / "builds.json").read_text())
        manifest["stock"], manifest["refund"] = manifest["refund"], manifest["stock"]
        path = self.file.with_name("builds.json")
        path.write_text(json.dumps(manifest, indent=2) + "\n")
        self.file.write_text(self.source)
        with self.assertRaisesRegex(ValueError, "builds.json differs"):
            compare(self.file.parent)

    def test_missing_sample(self):
        self.file.write_text("\n".join(self.source.splitlines()[:-1]))
        with self.assertRaises(ValueError):
            list(claims(self.file))

    def test_bad_grant(self):
        with self.assertRaisesRegex(ValueError, "admission"):
            self.alter("write0", large=200)

    def test_missing_return(self):
        with self.assertRaisesRegex(ValueError, "balance"):
            self.alter("write1", returned=0)

    def test_early_refund_with_consistent_admission(self):
        self.rejected(self.alter("write1", available=1024, small=200, large=200))

    def test_balanced_premature_return(self):
        self.rejected(self.alter("cancel", held=720896, returned=65536))

    def test_extra_successor(self):
        self.rejected(self.alter("producer1", successors=5))

    def rejected(self, statement):
        with self.assertRaisesRegex(ValueError, "decide"):
            prove([statement])
