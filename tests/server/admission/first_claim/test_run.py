"""Compare the recorded silent launches with the idealized successful scans."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from ..batch_limit import idle
from .run import ARMS

HERE = Path(__file__).resolve().parent


def checkpoints(row):
    # Each positive poll in this saved capture made progress. Count releases
    # and admissions before the next poll, never from client reply time.
    polls = row["poll_ns"]
    if not polls or idle.failed(row):
        raise ValueError("incomplete silent launch")
    for index, (start, stop) in enumerate(zip(polls, polls[1:] + [row["checked_ns"]]), 1):
        batch = [c for c in row["claims"] if c["poll"] == start]
        if not batch or any(c["release"] >= stop for c in batch):
            raise ValueError("claim missing or unresolved at next checkpoint")
        closed = sum(c["release"] < stop for c in row["claims"])
        accepted = sum(w["accept"] < stop for w in row["waiters"])
        if accepted != min(closed, row["count"]):
            raise ValueError("queue did not settle before next checkpoint")
        yield index, closed, accepted


class SavedScans(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((HERE / "idle.json").read_text())

    def test_observations(self):
        statements = [(HERE / "Policy.lean").read_text(), "open FirstClaim"]
        for arm in ARMS:
            rows = self.data[arm]["launches"]
            self.assertEqual(len(rows), 8)
            for row in rows:
                demand = row["count"]
                idle.validate(row, demand, single=False)
                for index, closed, accepted in checkpoints(row):
                    statements.append(f"example : totals .{arm} {demand} {index} = "
                                      f"({closed}, {accepted}) := by decide")
        self.assertEqual(len(statements) - 2, 20)
        with tempfile.TemporaryDirectory() as work:
            proof = Path(work) / "Scans.lean"
            proof.write_text("\n".join(statements) + "\n")
            subprocess.run(["lean", "-DwarningAsError=true", proof], check=True, timeout=60)

    def test_saved_poll_gaps(self):
        # A control moved the second poll to just after first acceptance.
        # Settlement still held. Check the reported extrema independently
        # of that ordering, without imposing a new gate on fresh captures.
        bursts = [r["poll_ns"] for r in self.data["first"]["launches"] if r["count"] == 16]
        gaps = [second - first for first, second in bursts]
        self.assertEqual(len(gaps), 4)
        self.assertEqual((min(gaps), max(gaps)), (106_548_679, 112_857_853))

    def test_settlement(self):
        row = next(r for r in self.data["first"]["launches"] if r["count"] == 16)
        boundary = row["poll_ns"][1]
        earliest = min(row["waiters"], key=lambda w: w["accept"])
        earliest["accept"] = boundary
        with self.assertRaisesRegex(ValueError, "queue did not settle"):
            list(checkpoints(row))
        min(row["claims"], key=lambda c: c["poll"])["release"] = boundary
        with self.assertRaisesRegex(ValueError, "unresolved"):
            list(checkpoints(row))
