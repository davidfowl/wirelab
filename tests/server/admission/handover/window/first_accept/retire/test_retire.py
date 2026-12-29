from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import replay
from .build import ROOT, extend
from .boundary import function, lean, MS


def captured(case, name, which="first"):
    [row] = [r for r in replay.read(replay.HERE/f"{which}.jsonl") if (r["case"], r["name"]) == (case, name)]
    return row


class Retire(unittest.TestCase):
    def test_missing_reverse(self):
        with TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "missing reverse run"):
                replay.review(Path(directory))

    def test_change(self):
        source = (ROOT/"src/blood/room.blood").read_text()
        candidate = extend(source, False)
        # The first is the recorded watcher, the second starts from the source after #396.
        self.assertIn(sha256(candidate.encode()).hexdigest(),
                      ("1111755db49b4e6e7039968dffec5163044e89eafb18aa4b762fa3b1e7bb4aa8",
                       "150574bdde4d0f76d22b5ede225960c09a47970eabd18d40a71d162c70288e13"))
        for name in ("give_up", "accept_clients", "ready_now", "call", "vacate"):
            self.assertEqual(function(source, name), function(candidate, name))

    def test_shift(self):
        for file in ("first", "repeat"):
            for name in ("ordinary", "stock", "floor", "move", "plain"):
                row = captured("shift", name, file)
                replay.socket_checks(row)
                result, _ = replay.watcher(row, [])
                self.assertEqual(row["passed"], name in ("move", "plain"))
                self.assertTrue(row["waiter_ok"])
                if name in ("stock", "floor"):
                    self.assertEqual(result, "before target")
                if name == "move":
                    self.assertEqual(result, "announced")

    def test_missed_setup(self):
        row = captured("soon", "stock")
        self.assertTrue(row["passed"])
        self.assertGreater(row["sent_ns"], row["target_ns"])
        with self.assertRaisesRegex(ValueError, "unordered clock"):
            replay.socket_checks(row)

    def test_late_target_and_pause(self):
        for file in ("first", "repeat"):
            for case, reason in (("paused", "between target and send"), ("late", "before target")):
                row = captured(case, "move", file)
                self.assertFalse(row["passed"])
                self.assertTrue(row["waiter_ok"])
                replay.socket_checks(row)
                self.assertEqual(replay.watcher(row, [])[0], reason)
                self.assertLess(row["reuse_sent_ns"], row["reuse_failed_ns"])

    def test_waiter_equality(self):
        row = captured("absent", "move")
        row["received_ns"] = row["start_ns"] + 1000*MS
        with self.assertRaises(ValueError):
            replay.socket_checks(row)

    def test_shift_did_not_use_new_veto(self):
        row = captured("shift", "move")
        row["events"] = [e for e in row["events"] if e[0] != "N"]
        with self.assertRaisesRegex(ValueError, "new veto"):
            replay.watcher(row, [])

    def test_stale_slot(self):
        row = captured("absent", "move")
        retirement = next(e for e in row["events"] if e[0] == "R")
        retirement[2] += 1
        with self.assertRaisesRegex(ValueError, "generation"):
            replay.watcher(row, [])

    def test_selection(self):
        row = captured("shift", "floor")
        scans = [e for e in row["events"] if e[0] == "N"]
        row["events"].remove(scans[-1])
        with self.assertRaisesRegex(ValueError, "selection"):
            replay.watcher(row, [])

    def test_order(self):
        cases = [(5, 10, a, b) for a,b in ((1,4), (1,5), (5,7), (6,8), (8,10))]
        answers = [replay.order(*case) for case in cases]
        self.assertEqual(answers, [1,0,0,2,0])
        self.assertEqual(answers, lean([(1, *case) for case in cases]))

    def test_burst(self):
        rows = replay.read(replay.HERE/"bursts.jsonl")
        builds = {name: captured("shift", name)["sha256"] for name in ("ordinary", "plain")}
        for row, point in zip(rows, replay.bursts.schedule(), strict=True):
            expected = "admission deadline" if row["slots"] == 8 else "excess retirements"
            order = ["wrong set of closed clients"] if point[2] == 1 and point[-1] == "plain" else []
            self.assertEqual(replay.burst_result(row, point, builds), [*order, expected])
            row["reused"] -= 1
            with self.assertRaisesRegex(ValueError, "missing survivor"):
                replay.burst_result(row, point, builds)
