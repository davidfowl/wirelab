"""Challenge each distinction separately from the archived negative verdicts."""
import unittest

from . import guard, replay


def sample(name, index):
    return replay.read(replay.HERE/(name+".jsonl"))[index]


class TurnTests(unittest.TestCase):
    def test_complete(self):
        cases = replay.review(replay.HERE)
        self.assertEqual(len(cases), 16)
        self.assertEqual(sum(case[-1] for case in cases), 19)
        self.assertEqual({arm for _, _, _, arm, _ in cases}, {"stock", "veto"})
        self.assertEqual({(s, n) for _, s, n, _, _ in cases}, {(16, 1), (24, 1), (24, 2)})

    def test_right_counts_wrong_owner(self):
        row = sample("wide-first", 4)
        row["closed"] = [1]
        with self.assertRaisesRegex(ValueError, "closed clients"):
            replay.audit(row, (24, 1, "refill"), {})

    def test_late_unchanged_count(self):
        row = sample("wide-first", 4)
        stamp, = row["stamps"]
        stamp[-1] = stamp[0]+1000000000
        with self.assertRaisesRegex(ValueError, "deadline"):
            replay.audit(row, (24, 1, "refill"), {})

    def test_public_gate(self):
        for name, start in (("wide-first", 3), ("wide-reverse", 3)):
            expected = [2, 0, 1] if name == "wide-first" else [1, 0, 2]
            for i, extra in enumerate(expected):
                self.assertEqual(guard.surplus(sample(name, start+i)), extra)
        with self.assertRaisesRegex(ValueError, "wrong load"):
            guard.surplus(sample("first", 3))

    def test_wrong_binary(self):
        row = sample("wide-first", 4)
        row["sha256"] = replay.PINS["stock"]
        with self.assertRaisesRegex(ValueError, "binary"):
            replay.audit(row, (24, 1, "refill"), {})

    def test_blind_spot(self):
        row = sample("wide-first", 5)
        # The general rule allows up to a share. The tighter test also
        # reconciles what happened with the watcher in that executable.
        replay.sockets(row, 24, 1)
        row["closed"], row["reused"] = [0], 24
        with self.assertRaisesRegex(ValueError, "unexpected displacement"):
            replay.audit(row, (24, 1, "veto"), {(24, 1): {"veto": 2}})

    def test_demand_and_commit(self):
        for tag, index, error in (("D", 2, "missing veto"), ("R", 4, "generation"),
                                  ("S", 3, "watch registration"), ("W", 2, "missing visit"),
                                  ("A", 3, "client identity")):
            with self.subTest(tag=tag):
                row = sample("trace", 0)
                event = next(e for e in reversed(row["events"]) if e[0] == tag)
                event[index] += 1
                with self.assertRaisesRegex(ValueError, error):
                    replay.turnover(row)

    def test_warmup(self):
        for tag, field, reason in [("E", 1, "warmup vacancy"), ("A", 4, "accept order"),
                                  ("W", 3, "serial warmup")]:
            with self.subTest(tag=tag):
                row = sample("trace", 0)
                event = next(e for e in row["events"] if e[0] == tag)
                event[field] = {"E": 24, "A": 0, "W": 10**18}[tag]
                with self.assertRaisesRegex(ValueError, reason):
                    replay.turnover(row)

    def test_late_worker(self):
        row = sample("trace", 2)
        worker = next(e for e in reversed(row["events"]) if e[0] == "W")
        worker[-1] += 100000000000
        with self.assertRaisesRegex(ValueError, "visit after client receipt"):
            replay.turnover(row)

    def test_extra_action(self):
        row = sample("trace", 0)
        row["events"].append(["E", 1, 1, 2, 0])
        with self.assertRaisesRegex(ValueError, "extra action"):
            replay.turnover(row)

    def test_retry_is_not_empty(self):
        row = sample("trace", 1)
        event = next(e for e in reversed(row["events"]) if e[0] == "E")
        event[-1] = event[-2]+1
        with self.assertRaisesRegex(ValueError, "expected unfilled"):
            replay.turnover(row)

    def test_short_handover(self):
        row = sample("handover", 0)
        row["rows"].pop()
        with self.assertRaisesRegex(ValueError, "short success"):
            replay.handover(row, "refill")

    def test_hidden_handover_loss(self):
        for phase, key, value in [(1, "lost", 1), (2, "noticed", 1), (0, "replies", 0)]:
            row = sample("handover", 0)
            row["rows"][phase]["observed"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.handover(row, "refill")

    def test_missing_empty_attempt(self):
        row = sample("trace", 0)
        row["events"].remove(next(e for e in row["events"] if e[0] == "E"))
        with self.assertRaisesRegex(ValueError, "warmup sequence"):
            replay.turnover(row)

    def test_phase_consistency(self):
        for key, value in [("most", 500), ("shortest_ms", None)]:
            row = sample("handover", 0)
            row["rows"][0]["observed"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                replay.handover(row, "refill")

    def test_wrong_handover(self):
        row = sample("handover", 1)
        row["result"] = None
        with self.assertRaisesRegex(ValueError, "wrong verdict"):
            replay.handover(row, "fault0")
