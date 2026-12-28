"""Keep every original deadline verdict, including those before the last send."""
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from . import coincident as c, move_replay


class Coincidence(unittest.TestCase):
    def test_equal_totals_do_not_imply_overlap(self):
        a = [(2, 7, "exchange"), (7, 7, "wake"), (7, 13, "wake")]
        b = [(4, 9, "exchange"), (9, 15, "wake")]
        expected = dict(exchange=3, mixed=2, wake=4)
        for streams in ([a, b], [b, a], [a, b] * 4):
            self.assertEqual(c.simultaneous(streams), expected)
            self.assertEqual(c.simultaneous(streams, since=8), dict(mixed=1, wake=4))
        self.assertFalse(c.simultaneous([a, [(13, 18, "exchange"), (18, 24, "wake")]]))
        with self.assertRaisesRegex(ValueError, "overlapping"):
            c.simultaneous([a, [(1, 10, "exchange"), (9, 12, "wake")]])

    def test_new_leader_and_strict_cutoff(self):
        t = c.LIMIT
        paths = ((t + 1, 1, 2), (t + 2, 3, 1)) * 4
        wave = c.Wave("tie", t + 4, paths, 1, 0, 0, 1)
        self.assertEqual(wave.minima(), (t, t - 1, t - 1))
        self.assertEqual(wave.shorter(99), t)
        self.assertEqual(wave.shorter(100), t - 1)
        c.cross_check([wave])
        with self.assertRaisesRegex(ValueError, "percentage"):
            wave.shorter(101)

    def test_impossible_common_time(self):
        bad = c.Wave("bad", c.LIMIT, ((5, 1, 1),) * 8, 3, 0, 0, 3)
        result = subprocess.run(["lean", "-DwarningAsError=true", "--run", c.HERE / "Coincident.lean"],
                                text=True, input=bad.vector() + "\n", capture_output=True, timeout=45)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("covering common time", result.stdout + result.stderr)


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.waves, cls.ordinary = c.load()

    def test_both_orders(self):
        c.cross_check(self.waves)
        self.assertEqual(c.totals(self.waves), (52, 31, 28, 17, 6, 11))
        self.assertEqual(c.sensitivity(self.waves), [2, 6, 12, 22])
        self.assertEqual(sum(len(rows) for rows in self.ordinary.values()), 52)
        self.assertEqual(sum(rows.count(False) for rows in self.ordinary.values()), 33)
        self.assertEqual(sum(w.common for w in self.waves), 1324546579)
        self.assertEqual(sum(w.common - w.during_wait for w in self.waves), 265773178)
        self.assertEqual(sum(w.exchange for w in self.waves), 334462219)
        self.assertEqual(sum(w.wake for w in self.waves), 66100710)
        late = [w for w in self.waves if w.first >= c.LIMIT]
        self.assertEqual(sum(w.first - w.during_wait < c.LIMIT for w in late), 7)
        self.assertEqual(sum(min(w.minima()[1:]) >= c.LIMIT for w in late), 5)

    def test_measured_verdicts(self):
        tool = os.environ.get("VIGIL", move_replay.MODEL.parents[2] / "vigil/bin/vigil")
        with TemporaryDirectory() as folder:
            path = Path(folder) / "observed.trace"
            with path.open("w") as stream:
                for i, w in enumerate(self.waves):
                    verdict = "holds" if w.elapsed < c.LIMIT else "violates partial_admission"
                    stream.write(f'trace "wave {i}"\n  expect {verdict}\n  partial_wait(1) 0\n'
                                 f'  first_suffix(1) {w.first // c.MS}\n'
                                 f'  partial_verified(1) {w.elapsed // c.MS}\n')
            result = subprocess.run([tool, "judge", move_replay.MODEL, path, "--unit", "ms"],
                                    text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
