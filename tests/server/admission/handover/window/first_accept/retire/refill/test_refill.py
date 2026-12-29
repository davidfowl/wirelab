from hashlib import sha256
import unittest

from . import build, replay


def traced(waiting):
    return next(row for row in replay.read(replay.HERE/"trace.jsonl") if row["waiting"] == waiting)


class Refill(unittest.TestCase):
    def test_same_selection(self):
        stock = (build.ROOT / "src/blood/room.blood").read_text()
        guarded = build.candidate(build.patch(stock, wide=True))
        joint = build.combined(stock)
        # The first is the recorded watcher, the second starts from the source after #396.
        self.assertIn(sha256(joint.encode()).hexdigest(),
                      ("79d99a2c1d0b0d40bbf1ec722d2120e3a630644eab7a55ed6c77499f77f93136",
                       "cc75f93e548f2a7310fec683e62d3544811aefc8df7902c6b1eaa64c73731b73"))
        for name in ("give_up", "make_room", "following_scan", "retirement_budget", "accept_some"):
            self.assertEqual(build.function(guarded, name), build.function(joint, name))
        self.assertEqual(build.function(joint, "protected_wait"),
                         build.function(build.extend(stock, False), "protected_wait"))
        with self.assertRaises(ValueError):
            build.combined(stock + " ")

    def test_baseline(self):
        for series in ("first", "repeat"):
            rows = replay.read(replay.HERE/f"{series}.jsonl")
            prior = [row for row in rows if row.get("policy") == "plain"]
            self.assertEqual(sum(len(row["closed"]) for row in prior), 200)
            self.assertEqual(sum(row["reused"] for row in prior), 906)
            for row in rows:
                if row.get("policy") == "joint":
                    self.assertEqual(row["closed"], list(range(row["waiting"])))
                    self.assertEqual(row["reused"], row["slots"])

    def test_late_setup(self):
        row = next(r for r in replay.read(replay.HERE/"repeat.jsonl") if r.get("name") == "joint")
        self.assertTrue(row["passed"])
        self.assertGreater(row["sent_ns"], row["target_ns"])
        with self.assertRaisesRegex(ValueError, "unordered clock"):
            replay.socket_checks(row)

    def test_late_reply(self):
        row = traced(1)
        row["stamps"][0][-1] = row["stamps"][0][0] + 1_000_000_000
        row["elapsed_ns"] += 1_000_000_000
        self.assertEqual(replay.verify(row, (0, 512, 1, "whole", "trace"), {}), [0])

    def test_changed_owner(self):
        row = traced(1)
        sample = next(e for e in row["events"] if e[0] == "E")
        sample[2] -= 1
        with self.assertRaisesRegex(ValueError, "wrong occupant"):
            replay.trace(row, [])

    def test_younger(self):
        row = traced(65)
        first, second, *_ = [i for i, e in enumerate(row["events"]) if e[0] == "R"]
        row["events"][first] = row["events"][second]
        with self.assertRaisesRegex(ValueError, "idle rank"):
            replay.trace(row, [])

    def test_refill(self):
        row = traced(8)
        position = next(i for i,e in enumerate(row["events"]) if e[0] == "R")
        row["events"][position+1][-1] = 64
        with self.assertRaisesRegex(ValueError, "inline refill"):
            replay.trace(row, [])

    def test_tie(self):
        with self.assertRaisesRegex(ValueError, "Lean selection"):
            replay.rank([([65, 64], 65)])
        replay.rank([([65, 64], 64)])

    def test_following_scan(self):
        row = traced(8)
        events = row["events"]
        first = next(i for i, e in enumerate(events) if e[0] == "R")
        self.assertEqual(events[first+2][0], "N")
        events[first+2][1] = events[first+1][2] + 50*replay.MS - 1
        with self.assertRaisesRegex(ValueError, "early following"):
            replay.trace(row, [])
