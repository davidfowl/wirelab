from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from . import build, replay

MS = replay.MS


def synthetic(delay, hold):
    # Give the watcher no additional scheduling cost. Each deadline is tight.
    first = notice = 10*MS
    confirm = first + 50*MS
    turns = []
    for _ in range(7):
        end = confirm + hold
        wake = max(end, notice + 100*MS)
        notice = wake + delay
        turns.append((confirm, end, wake, notice))
        confirm = max(notice + 50*MS, end + 100*MS)
    return first, confirm, turns


class Timing(unittest.TestCase):
    def test_retain_all_failures(self):
        with redirect_stdout(StringIO()):
            misses = replay.review()
        both = [(order, phase, build.BOTH, [8]) for order in ("delay", "repeat") for phase in (0, 40)]
        first = [("first", phase, name, [8]) for phase in (0, 40)
                 for name in ("pair_scan_trace", "pair_fill_trace", build.BOTH)]
        self.assertEqual(misses, both + first + [("reverse", 0, build.BOTH, [8])])

    def test_deadline_counts_from_eighth_connect_and_excludes_equality(self):
        row = replay.pair.read(replay.HERE/"first.jsonl")[0]
        point = replay.points("first")[0]
        last = row["stamps"][-1]
        for offset in (-1, 0, 1):
            last[2] = last[0] + 1000*MS + offset
            with self.subTest(offset=offset):
                late, _ = replay.check(row, point, replay.PINS, [], [])
                self.assertEqual(late, [] if offset < 0 else [7])

    def test_overlap_and_one_tick_either_side(self):
        cases = []
        for scan, fill in build.HOLDS.values():
            for delta in (-1, 0, 1):
                case = synthetic(scan*(35*MS + delta), fill*(35*MS + delta))
                n, last, _ = case
                self.assertEqual(last-n, 750*MS + 7*max(scan, fill)*(35*MS + delta))
                self.assertEqual(replay.bounds(*case)[2], last)
                cases.append(case)
        replay.prove(cases)

    def test_slow_refill_can_also_postpone_next_observation(self):
        case = synthetic(60*MS, 60*MS)
        start = case[0]
        # If refill finishes after the next observation was due, its
        # overrun and the subsequent poll lag can both matter.
        self.assertEqual(replay.bounds(*case), (start+1170*MS, start+1170*MS, start+1240*MS))
        replay.prove([case])

    def test_worker_during_burst_cannot_stand_in_for_warmup(self):
        for index in (0, 8):
            row = replay.pair.read(replay.HERE/"first.jsonl")[1]
            key = replay.pair.accepted(row["events"])[index][:2]
            worker, = [e for e in row["events"] if e[0] == "W" and e[1:3] == key]
            worker[-1] = row["start"]
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "startup|incumbent"):
                replay.check(row, replay.points("first")[1], replay.PINS, [], [])

    def test_early_accept_rejected(self):
        n, last, times = synthetic(35*MS, 35*MS)
        with self.assertRaisesRegex(ValueError, "lower bound"):
            replay.bounds(n, last-1, times)

    def test_identity_and_reuse(self):
        row = replay.pair.read(replay.HERE/"first.jsonl")[0]
        point = replay.points("first")[0]
        for update, why in [({"sha256": replay.old.HELLO}, "changed binary"),
                            ({"reused": 7}, "missing survivor"),
                            ({"stamps": row["stamps"][:-1]}, "incomplete burst"),
                            ({"events": [["N", 0]]}, "unexpected instrumentation")]:
            with self.subTest(why=why), self.assertRaisesRegex(ValueError, why):
                replay.check(dict(row, **update), point, replay.PINS, [], [])

    def test_one_delay_cannot_cover_the_other(self):
        for index, reason in [(2, "refill interval"), (3, "post-poll interval")]:
            row = replay.pair.read(replay.HERE/"first.jsonl")[index]
            schedule = []
            replay.pair.trace(row, schedule, [])
            row["policy"] = build.BOTH
            with self.assertRaisesRegex(ValueError, reason):
                replay.intervals(row, schedule)

    def test_identical_watcher_except_for_holds(self):
        sources = {}
        for name in build.HOLDS:
            with TemporaryDirectory() as tmp:
                dest = build.prepare(Path(tmp), name)
                sources[name] = (dest/"src/blood/room.blood").read_text()
        head, middle, tail = sources[build.BOTH].split(build.prior.HOLD)
        self.assertIn("state.pause_scan", head)
        self.assertIn("let finished =", tail)
        self.assertEqual(sources["pair_none_trace"], head + middle + tail)
        self.assertEqual(sources["pair_scan_trace"], head + build.prior.HOLD + middle + tail)
        self.assertEqual(sources["pair_fill_trace"], head + middle + build.prior.HOLD + tail)
