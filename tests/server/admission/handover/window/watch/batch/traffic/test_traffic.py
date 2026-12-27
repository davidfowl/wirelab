import subprocess
import unittest

from . import replay
from .run import CASES, CYCLES, WINDOW


def sample(i):
    return replay.read(replay.HERE / "traffic.jsonl")[1]["waves"][i]


class TrafficTests(unittest.TestCase):
    def test_archive(self):
        runs, controls, crowded = replay.review(replay.HERE)
        self.assertEqual(sum(len(r["waves"]) for r in runs), 8 * len(CASES) * CYCLES)
        self.assertEqual(len(controls), 26)
        self.assertEqual(len(crowded), 4)
        self.assertTrue(all(r["error"] is None for r in crowded))
        for row in runs:
            totals = tuple(sum(len(w["closed"]) if key == "closed" else w[key]
                               for w in row["waves"]) for key in ("closed", "reused", "extra"))
            expected = (1152, 14280, 1080) if row["policy"] == "current" else (120, 15312, 48)
            self.assertEqual(totals, expected)
        self.assertTrue(all(replay.passed(r["case"], r) for r in controls))
        self.assertTrue(any(len(w["closed"]) > len(w["stamps"])
                            for r in runs if r["policy"] == "current" for w in r["waves"]))
        self.assertTrue(any(w["departure"] and w["extra"] and
                            max(t for _, _, t in w["stamps"]) < w["departure"][0]
                            for r in runs if r["policy"] == "wide" for w in r["waves"]))

    def test_wait_includes_connect(self):
        w = sample(1)
        w["stamps"][0][2] = w["stamps"][0][0] + WINDOW
        with self.assertRaisesRegex(ValueError, "deadline"):
            replay.wave(w, CASES[1], True)

    def test_departure_is_not_a_retirement(self):
        w = sample(2)
        w["closed"].append(511)
        with self.assertRaisesRegex(ValueError, "departure counted"):
            replay.wave(w, CASES[2], True)

    def test_disallow_early_client_close(self):
        w = sample(3)
        w["departure"][0] = w["stamps"][-1][1] + 1
        with self.assertRaisesRegex(ValueError, "clock"):
            replay.wave(w, CASES[3], True)

    def test_reconnect_cannot_buy_reuse(self):
        w = sample(4)
        w["extra"] -= 1
        w["reused"] += 1
        with self.assertRaisesRegex(ValueError, "survivor"):
            replay.wave(w, CASES[4], True)

    def test_lean_rejects_stale_queue_observation(self):
        for point in ((1, 0, 2, 1, 1, 0), (2, 1, 1, 0, 1, 1), (2, 1, 2, 0, 1, 1)):
            with self.subTest(point=point), self.assertRaises(subprocess.CalledProcessError) as error:
                replay.lean([point])
            self.assertIn(b"incompatible wave", error.exception.stderr)

    def test_loss_cannot_be_discarded(self):
        r = replay.read(replay.HERE / "steady.jsonl")[0]
        r.update(lost=r["lost"] + 1, error=None)
        with self.assertRaisesRegex(ValueError, "verdict"):
            replay.steady(r)
