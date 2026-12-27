"""Reject changes that a normal Hello World result could conceal."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from .report import archive, check


class Handoff(unittest.TestCase):
    def setUp(self):
        self.data = archive()
        self.byte = self.data["observe"][0]["events"]

    def test_recordings(self):
        check(self.data)
        self.assertEqual(sum(row[4] for row in self.byte), len(self.byte)*(len(self.byte)+1)//2)

    def test_observed_capacity_in_lean(self):
        guards = []
        for row in self.data["observe"]:
            if row["policy"] == "bounded":
                for _, n, source, cap, *_ in row["events"]:
                    guards.append(f"#guard HeadHandoff.kept {n} {source} == {cap}")
        self.assertEqual(len(guards), 331)
        proof = Path(__file__).with_name("Handoff.lean").read_text()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "Replay.lean"
            path.write_text(proof + "\n" + "\n".join(guards))
            subprocess.run(["lean", "-DwarningAsError=true", path], check=True)

    def test_forgotten_prefix(self):
        self.byte[1][0] = 0
        with self.assertRaisesRegex(ValueError, "prefix length"):
            check(self.data)

    def test_hidden_cost(self):
        self.byte[1][4] = 0
        with self.assertRaisesRegex(ValueError, "handoff"):
            check(self.data)

    def test_move_violates_small_buffer_rule(self):
        # Substitute the real unconditional transfer for the first
        # bounded suspension. Both built the same valid request.
        rows = self.data["observe"]
        move, bounded = [r for r in rows if r["case"] == "byte"][1:]
        bounded["events"][0][2:5] = move["events"][0][2:5]
        with self.assertRaisesRegex(ValueError, "handoff"):
            check(self.data)

    def test_extended_deadline(self):
        self.byte[2][-1] += 1
        with self.assertRaisesRegex(ValueError, "deadline"):
            check(self.data)

    def test_missing_pipeline_reply(self):
        self.data["fragments"][0]["replies"] -= 1
        with self.assertRaisesRegex(ValueError, "paired replies"):
            check(self.data)

    def test_wrong_control(self):
        self.data["prompt"][0]["binary"] = self.data["prompt"][1]["binary"]
        with self.assertRaisesRegex(ValueError, "binary identity"):
            check(self.data)

    def test_same_core(self):
        self.data["fragments-apart"][0]["server_cpus"] = [0]
        with self.assertRaisesRegex(ValueError, "placement"):
            check(self.data)

    def test_strict_probe_target(self):
        self.data["fragments"][0]["periods"][0][1] = 10**9
        with self.assertRaisesRegex(ValueError, "probe"):
            check(self.data)
