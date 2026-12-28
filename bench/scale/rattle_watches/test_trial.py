"""Preserve missing replies, measurement boundaries and identity failures."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

from . import full, trial

HERE = Path(__file__).parent


class Replay(unittest.TestCase):
    def setUp(self):
        self.lines = (HERE / "guarded.jsonl").read_text().splitlines()

    def test_independent_order(self):
        self.assertEqual(list(trial.schedule(True)), list(reversed(list(trial.schedule()))))

    def test_direct_only_by_request(self):
        rows = (HERE / "first.jsonl").read_text().splitlines()
        groups = trial.read(rows, direct=True)
        self.assertEqual(sum(r["status"] != "ok" for seq in groups.values() for r in seq), 4)
        with self.assertRaises(ValueError):
            trial.read(rows)

    def test_incomplete_launch(self):
        with self.assertRaises(ValueError):
            trial.read(self.lines[:-1])

    def test_binary_change(self):
        row = json.loads(self.lines[1])
        row["sha256"] = trial.PINS["watches"]
        self.lines[1] = json.dumps(row)
        with self.assertRaisesRegex(ValueError, "binary"):
            trial.read(self.lines)

    def test_reply_count(self):
        row = json.loads(self.lines[0])
        row["result"]["checked"] -= 1
        self.lines[0] = json.dumps(row)
        with self.assertRaisesRegex(ValueError, "missing replies"):
            trial.read(self.lines)

    def test_registration_limit(self):
        row = json.loads(self.lines[1])
        self.assertEqual(row["arm"], "four")
        row["registrations"] = [0, 0, 0, 129]
        self.lines[1] = json.dumps(row)
        with self.assertRaisesRegex(ValueError, "room capacity"):
            trial.read(self.lines)

    def test_aggregate_count_can_hide_a_wrong_peer(self):
        lines = (HERE / "full.jsonl").read_text().splitlines()
        row = next(x for x in map(json.loads, lines) if x["arm"] == "four" and x["waiting"] == 1)
        self.assertEqual((row["closed"], row["reused"]), ([1], 512))
        with self.assertRaisesRegex(ValueError, "wrong set"):
            full.sockets(row, 512, 1)
        full.sockets(dict(row, closed=[0]), 512, 1)
        with redirect_stdout(StringIO()):
            self.assertEqual(full.replay(lines), 1)

    def test_distinct_adapters(self):
        with self.assertRaisesRegex(ValueError, "binary"):
            trial.read(self.lines, variant="oldest")

    def test_partial_group_has_no_paired_win(self):
        from .pairs import ratios
        groups = trial.read(self.lines)
        groups[1000, "four"][1]["status"] = "wave failed"
        with self.assertRaisesRegex(ValueError, "incomplete"):
            ratios(groups, 1000, "four", "Hyper")

    def test_unpaired_rounds(self):
        from .pairs import ratios
        groups = trial.read(self.lines)
        groups[1000, "four"].reverse()
        with self.assertRaisesRegex(ValueError, "round"):
            ratios(groups, 1000, "four", "stock")

    def test_first_owner_on_the_same_schedule(self):
        lines = (HERE / "oldest-full.jsonl").read_text().splitlines()
        row = next(x for x in map(json.loads, lines) if x["arm"] == "four" and x["waiting"] == 1)
        self.assertEqual(row["sha256"], trial.PINS["oldest"])
        full.sockets(row, 512, 1)
        self.assertEqual(row["closed"], [0])
        with self.assertRaisesRegex(ValueError, "wrong set"):
            full.sockets(dict(row, closed=[1]), 512, 1)

    def test_extra_closure_within_deadline(self):
        lines = (HERE / "oldest-full-repeat.jsonl").read_text().splitlines()
        row = next(x for x in map(json.loads, lines) if x["arm"] == "two" and x["waiting"] == 8)
        self.assertEqual((row["closed"], row["reused"]), (list(range(9)), 511))
        full.sockets(row, 512, 8)
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(full.replay(lines, variant="oldest"), 1)
        self.assertIn("extra closures", output.getvalue())

    def test_two_room_recheck(self):
        for name in ("commit-full", "commit-full-repeat"):
            rows = map(json.loads, (HERE / (name + ".jsonl")).read_text().splitlines())
            row = next(x for x in rows if x["arm"] == "two" and x["waiting"] == 8)
            full.sockets(row, 512, 8)
            self.assertEqual((row["closed"], row["reused"]), (list(range(8)), 512))

    def test_wrong_peer_changes_failure_set_even_when_exit_is_red(self):
        lines = (HERE / "balance-full.jsonl").read_text().splitlines()
        def failures():
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(full.replay(lines, variant="balance"), 1)
            return [line.split()[:2] for line in output.getvalue().splitlines() if not line.endswith("pass")]
        old = [["stock", "8"], ["one", "8"], ["two", "8"]]
        self.assertEqual(failures(), old)
        for i, line in enumerate(lines):
            row = json.loads(line)
            if row["arm"] == "four" and row["waiting"] == 1:
                lines[i] = json.dumps(dict(row, closed=[1]))
        self.assertEqual(failures(), [["four", "1"], *old])

    def test_large_body_size_substitution(self):
        from . import bodies
        rows = (HERE / "bodies.jsonl").read_text().splitlines()
        with redirect_stdout(StringIO()):
            bodies.replay(rows)
        row = json.loads(rows[0])
        row["samples"][2][0] = 512
        with self.assertRaisesRegex(ValueError, "sample"):
            bodies.replay([json.dumps(row), *rows[1:]])

    def test_burst_keeps_exact_ownership_and_deadline_failure(self):
        rows = (HERE / "retain-burst.jsonl").read_text().splitlines()
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(full.replay(rows, variant="retain", large=True), 1)
        self.assertIn("admission deadline", output.getvalue())
        self.assertIn("exact True late 52 of 65", output.getvalue())
        row = json.loads(rows[0])
        row["closed"][-1] = 65
        with redirect_stdout(StringIO()) as changed:
            self.assertEqual(full.replay([json.dumps(row)], variant="retain", large=True), 1)
        self.assertIn("exact False", changed.getvalue())

    def test_refill_replays_need_the_same_deadline_and_owner(self):
        for suffix in ("", "-repeat"):
            rows = (HERE / ("refill-burst" + suffix + ".jsonl")).read_text().splitlines()
            with redirect_stdout(StringIO()):
                self.assertEqual(full.replay(rows, "refill", True), 0)
                row = json.loads(rows[0])
                row["closed"][-1] = 65
                self.assertEqual(full.replay([json.dumps(row)], "refill", True), 1)
                row = json.loads(rows[0])
                row["stamps"][0][2] = row["stamps"][0][0] + 1_000_000_000
                self.assertEqual(full.replay([json.dumps(row)], "refill", True), 1)

    def test_serialized_admission_keeps_stock_failure(self):
        for name in ("serial", "release"):
            burst = (HERE / (name + "-burst.jsonl")).read_text().splitlines()
            normal = (HERE / (name + "-full.jsonl")).read_text().splitlines()
            with redirect_stdout(StringIO()):
                self.assertEqual(full.replay(burst, name, True), 0)
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(full.replay(normal, name), 1)
            self.assertEqual([line.split()[:2] for line in output.getvalue().splitlines()
                              if not line.endswith("pass")], [["stock", "8"]])

    def test_joint_pairs_reject_a_repeated_forward_block(self):
        from .pairs import ratios
        with (HERE / "release.jsonl").open() as stream:
            forward = trial.read(stream, variant="release")
        with (HERE / "release-reverse.jsonl").open() as stream:
            backward = trial.read(stream, reverse=True, variant="release")
        with self.assertRaisesRegex(ValueError, "block order"):
            ratios(forward, 1000, "four", "Hyper", reverse=forward)
        for size, wins in ((100, 5), (1000, 8)):
            self.assertEqual(ratios(forward, size, "four", "Hyper", reverse=backward)[0], wins)
