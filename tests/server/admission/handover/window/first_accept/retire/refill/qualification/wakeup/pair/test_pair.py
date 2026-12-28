from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from unittest import TestCase

from ...production import function
from . import build, replay, returning
from .replay import HERE, MS, read


def row(name="pair_delay_trace"):
    return next(r for r in read(HERE/"trace.jsonl") if r["policy"] == name)


def tags(r, tag):
    return [e for e in r["events"] if e[0] == tag]


class Paired(TestCase):
    def test_source(self):
        raw = (build.trial.ROOT/"src/blood/room.blood").read_text()
        previous = build.checked(build.trial.wakeup(build.trial.watcher(raw)))
        candidate = build.paired(previous)
        # The first is the recorded watcher, the second starts from the source after #396.
        self.assertIn(sha256(candidate.encode()).hexdigest(),
                      ("4721925958d2dab20d9df3816fad2a9609255c7a4acf28d0df176f4c2305232d",
                       "3ab60d4a5036ceee829dfb0d9d77b3312ef89d2074d4ab0205fcf4853af636f9"))
        for rule in ("retirement_budget", "give_up", "pressure_hint", "longest", "protected_wait", "accept_some"):
            self.assertEqual(function(candidate, rule), function(previous, rule))
        with self.assertRaisesRegex(ValueError, "different wake"):
            build.paired(candidate)

    def test_advancing_a_scan(self):
        sample = row()
        finish = tags(sample, "F")[0]
        poll = next(e for e in tags(sample, "P") if e[1] == tags(sample, "T")[0][1])
        finish[2] -= 1
        poll[3] -= 1
        poll[4] = max(0, poll[3]-poll[2])
        with self.assertRaisesRegex(ValueError, "look schedule"):
            replay.trace(sample, [], [])

    def test_missing_floor(self):
        sample = row()
        n = tags(sample, "N")[1][1]
        poll = next(e for e in tags(sample, "P") if e[1] == n)
        self.assertGreater(poll[3], n + 50*MS)
        poll[3] = n + 50*MS
        poll[4] = max(0, poll[3]-poll[2])
        with self.assertRaisesRegex(ValueError, "confirmation"):
            replay.trace(sample, [], [])

    def test_missing_hold(self):
        sample = row("prior_trace")
        sample["policy"] = "prior_delay_trace"
        with self.assertRaisesRegex(ValueError, "missing delay"):
            replay.trace(sample, [], [])

    def test_missing_turn(self):
        sample = row()
        sample["events"].remove(tags(sample, "F")[0])
        with self.assertRaisesRegex(ValueError, "wrong turns"):
            replay.trace(sample, [], [])

    def test_extra_attempt(self):
        sample = row()
        tags(sample, "T")[0][2] = 2
        with self.assertRaisesRegex(ValueError, "pressure"):
            replay.trace(sample, [], [])

    def test_delivery_after_peek(self):
        sample = row()
        sample["kernel"][0][1] = sample["kernel"][0][2]+1
        with self.assertRaisesRegex(ValueError, "delivery order"):
            replay.trace(sample, [], [])

    def test_inside_timestamp_bracket(self):
        sample = row()
        # A plausible timestamp within the inferred interval is indistinguishable.
        before = replay.trace(sample, [], [])
        sample["kernel"][0][0] = sample["kernel"][0][1]
        self.assertEqual(replay.trace(sample, [], []), before)

    def test_incorrect_close(self):
        wave = next(iter(read(HERE/"returning.jsonl")))
        wave["announced"] = not wave["announced"]
        with self.assertRaisesRegex(ValueError, "displacement"):
            returning.verify(wave)

    def test_boundary(self):
        wave = next(iter(read(HERE/"returning.jsonl")))
        b = wave["stamps"][1]
        b[2] = b[0] + 1000*MS
        self.assertFalse(returning.verify(wave))

    def test_setup_clock(self):
        sample = row()
        accept = tags(sample, "A")[0]
        accept[4] = accept[2]+1
        with self.assertRaisesRegex(ValueError, "accept clock"):
            replay.trace(sample, [], [])

    def test_incomplete(self):
        sample = next(r for r in read(HERE/"trace-reverse.jsonl") if "error" in r)
        replay.incomplete(sample)
        sample["stamps"] = []
        with self.assertRaisesRegex(ValueError, "invented completion"):
            replay.incomplete(sample)

    def test_results(self):
        out = StringIO()
        with redirect_stdout(out):
            failures = replay.review()
        self.assertEqual(failures, [
            ("trace", ("prior_delay_trace", 0, False), [7, 8]),
            ("trace", ("pair_delay_trace", 0, False), [8]),
            ("trace", ("prior_delay_trace", 40, False), [6, 7, 8]),
            ("trace", ("pair_delay_trace", 40, False), [8]),
            ("trace-reverse", ("pair_delay_trace", 40, False), [8]),
            ("trace-reverse", ("prior_delay_trace", 40, False), [7, 8]),
            ("trace-reverse", ("pair_delay_trace", 0, False), [8]),
            ("trace-reverse", ("prior_delay_trace", 0, False), "ValueError: unexpected announced close"),
        ])
        self.assertIn("56 paired looks and confirmations, 342 polls", out.getvalue())
