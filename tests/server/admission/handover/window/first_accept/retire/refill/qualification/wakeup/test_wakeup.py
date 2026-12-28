from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from unittest import TestCase

from . import build, replay
from ..production import function


def traced(phase=20):
    return next(r for r in replay.read(replay.HERE/"phase.jsonl")
                if r["policy"] == "wake_trace" and r["phase"] == phase and not r["paused"])


class Arrival(TestCase):
    def test_program(self):
        original = build.watcher((build.ROOT/"src/blood/room.blood").read_text())
        source = build.wakeup(original)
        # The first is the recorded watcher, the second starts from the source after #396.
        self.assertIn(sha256(source.encode()).hexdigest(),
                      ("159ed45f1dc8c3f2b101982f74831cc966a5d584a65899337174381d67f4e0f4",
                       "0ffc61ec678b598d6877fb29f4e525a9f6e7590c8240073a4205c0d75b4326a8"))
        for rule in ("give_up", "longest", "protected_wait", "following_scan", "retirement_budget", "accept_some"):
            self.assertEqual(function(source, rule), function(original, rule))
        with self.assertRaisesRegex(ValueError, "preimage"):
            build.wakeup(source)

    def test_replay(self):
        output = StringIO()
        with redirect_stdout(output):
            failures = replay.review(replay.HERE)
        self.assertEqual(failures, [
            ("phase", ("fresh", 40, False), [3, 4, 5, 6, 7, 8]),
            ("phase", ("wake_trace", 40, True), [8]),
            ("phase-reverse", ("wake_trace", 40, True), [8])])
        self.assertIn("523 polls 12 hints 11 before timer", output.getvalue())

    def test_event_after_original_timer(self):
        _, due, hint, notice, _ = replay.arrival(traced(0))
        self.assertGreater(hint, due)
        self.assertGreater(notice, hint)

    def test_duplicate_event(self):
        row = traced()
        row["events"].append(next(e for e in row["events"] if e[0] == "E"))
        with self.assertRaisesRegex(ValueError, "repeated wake"):
            replay.arrival(row)

    def test_wrong_timer(self):
        row = traced()
        next(e for e in row["events"] if e[0] == "E")[2] += 1
        with self.assertRaisesRegex(ValueError, "fallback"):
            replay.arrival(row)

    def test_missing_grace(self):
        row = traced()
        first = next(e[1] for e in row["events"] if e[0] == "N")
        poll = next(e for e in row["events"] if e[:2] == ["P", first])
        poll[3] -= 1
        poll[4] -= 1
        with self.assertRaisesRegex(ValueError, "grace"):
            replay.inspect(row, [], [])

    def test_kernel_after_peek(self):
        row = traced()
        row["kernel"][0][1] = row["kernel"][0][2] + 1
        with self.assertRaisesRegex(ValueError, "first byte"):
            replay.inspect(row, [], [])

    def test_missing_observer_pause(self):
        row = traced()
        row["paused"] = True
        with self.assertRaisesRegex(ValueError, "delay"):
            replay.inspect(row, [], [])

    def test_cannot_identify_write(self):
        row = traced()
        observed = replay.inspect(row, [], [])
        # Any stamp inside the order constraints still passes. There
        # is no independent sender timestamp or packet capture here.
        row["kernel"][0][0] += 1
        self.assertEqual(replay.inspect(row, [], []), observed)
