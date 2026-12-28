"""Check the workload, the room map and the reuse that rate alone cannot see."""
from hashlib import sha256
import json
from pathlib import Path
import unittest

from . import load, report, trial

HERE = Path(__file__).parent


class Workload(unittest.TestCase):
    def test_extreme_legal_eight_room_distribution(self):
        owners = "0"*104 + "".join(str(i)*128 for i in range(1, 8))
        single = load.select_indices(owners, 8, "single")
        spread = load.select_indices(owners, 8, "spread")
        self.assertEqual({owners[i] for i in single}, {"1"})
        counts = [sum(owners[i] == x for i in spread) for x in "01234567"]
        self.assertEqual(counts, [13]*4 + [12]*4)
        self.assertEqual(len(set(single)), 100)
        self.assertEqual(len(set(spread)), 100)
        with self.assertRaisesRegex(ValueError, "occupied slots"):
            load.select_indices(owners.replace("0", "1", 1), 8, "single")

    def test_missing_registration(self):
        with self.assertRaisesRegex(ValueError, "missing room"):
            load.select_indices("0"*1000, 2, "single")

    def test_schedule(self):
        forward = list(trial.schedule())
        self.assertEqual(list(reversed(forward)), list(trial.schedule(reverse=True)))
        for i in range(8):
            self.assertEqual({arm for _, arm in forward[i::8]}, set(trial.ORDER))


class Replay(unittest.TestCase):
    def setUp(self):
        self.lines = (HERE/"pilot.jsonl").read_text().splitlines()
        self.data = json.loads(self.lines[0])

    def altered(self, message):
        with self.assertRaisesRegex(ValueError, message):
            trial.read([json.dumps(self.data), *self.lines[1:]], pilot=True)

    def test_pilot(self):
        groups = trial.read(self.lines, pilot=True)
        self.assertEqual(sum(rows[0]["checked"] for rows in groups.values()), 8000)
        with self.assertRaises(ValueError):
            trial.read(self.lines)

    def test_single_cannot_be_relabelled_spread(self):
        self.data["selected"] = load.select_indices(self.data["owners"], 8, "spread")
        self.altered("assignment")

    def test_endpoint_map(self):
        self.data["end_map"] = sha256(self.data["owners"][::-1].encode()).hexdigest()
        self.altered("ownership changed")

    def test_lost_idle_peer(self):
        self.data["reused"] -= 1
        self.altered("missing reuse")

    def test_expanded_pool(self):
        self.data["workers"][0] += 1
        self.altered("fixed limits")

    def test_unchecked_wave(self):
        self.data["result"]["checked"] -= 1
        self.altered("missing replies")

    def test_unreported_miss(self):
        self.data["failure"] = "missing peer"
        self.altered("missing peer")

    def test_pairing(self):
        result = self.data["result"]
        rows = [dict(round=i, **result) for i in range(1, 9)]
        block = dict(a=rows, b=rows)
        self.assertEqual(report.paired([block], "a", "b"), (0, 1, 1, 1, 1, 1))
        with self.assertRaisesRegex(ValueError, "block order"):
            report.paired([block, block], "a", "b")
