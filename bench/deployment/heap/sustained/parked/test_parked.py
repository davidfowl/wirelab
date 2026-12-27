"""A warm graph must belong to the same build as its active run."""
import json
import unittest

from .report import HERE, graphs, prompts, records, sustained


class Parked(unittest.TestCase):
    def setUp(self):
        self.rows, _ = sustained.read(records(HERE / "trials.jsonl"), records(HERE / "idle.jsonl"))
        self.data = [json.loads((HERE / file).read_text()) for file in ("initial.json", "profiles.json")]
        self.samples = records(HERE / "prompt.jsonl")

    def test_archive(self):
        graphs(self.data, self.rows)
        self.assertEqual(sum(int(r["requests"]) for r in prompts(self.samples).values()), 360000)
        self.assertEqual(sum(r["checked"] for r in self.rows.values()), 2592000)

    def test_different_build(self):
        for sample in self.data:
            sample["split"]["library"] = sample["lift"]["library"]
        with self.assertRaisesRegex(ValueError, "different store"):
            graphs(self.data, self.rows)

    def test_missing_connection(self):
        self.data[0]["lift"]["checked"] -= 20
        with self.assertRaisesRegex(ValueError, "population"):
            graphs(self.data, self.rows)

    def test_histogram(self):
        counts = self.data[1]["split"]["continuations"]
        counts["144"] -= 1
        counts["448"] = 1
        with self.assertRaisesRegex(ValueError, "continuation sizes"):
            graphs(self.data, self.rows)

    def test_probe_client(self):
        for row in self.samples:
            if row["server"] == "split":
                row["client"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "control or client"):
            prompts(self.samples)

    def test_probe_order(self):
        with self.assertRaises(ValueError):
            prompts(self.samples[:-1])
        self.samples[0]["size"] = 65536
        with self.assertRaises(ValueError):
            prompts(self.samples)
