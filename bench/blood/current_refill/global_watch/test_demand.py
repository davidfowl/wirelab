"""Pressure the warmed-subset oracle without starting client traffic."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from unittest import TestCase

from . import demand, pool, build


class Demand(TestCase):
    def test_pool(self):
        src = pool.pool(build.adapter())
        self.assertIn("capacity != 1024", src)
        self.assertIn("total != 4 && total != 8", src)
        for count in (1, 2, 4):
            self.assertEqual(src.count(f"total / {count}, capacity"), count)
        with self.assertRaises(ValueError):
            pool.pool(src)

    def test_each_arm_occupies_each_position(self):
        plan = demand.plan()
        self.assertEqual(len(plan), 50)
        self.assertEqual(demand.plan(True), plan[::-1])
        for i in range(10):
            self.assertCountEqual([row[1:] for row in (plan + plan[::-1])[i::10]], demand.ORDER)

    def test_preserve_one_slow_shape(self):
        groups = {arm: {n: (100 if arm[0] == 0 else 110,) for n in range(1, 6)}
                  for arm in demand.ORDER}
        groups[4, 8, "single"][2] = (99,)
        groups[4, 8, "single"][4] = (100,)
        groups[4, 8, "single"][5] = (99,)
        with redirect_stdout(StringIO()):
            passed = demand.compare(groups)
        self.assertEqual(passed, {(2, 4), (2, 8), (4, 4)})

    def test_actual_capture(self):
        lines = Path(__file__).with_name("demand.jsonl").read_text().splitlines()
        steps = demand.plan()
        demand.read(lines, steps)
        for key, value in (("workers", [8, 8]), ("slots", [256, 256]),
                           ("reused", 999), ("end_map", "changed"), ("selected", [0]*100)):
            i = steps.index((1, 2, 8, "single"))
            row = json.loads(lines[i])
            row[key] = value
            mutated = lines.copy()
            mutated[i] = json.dumps(row)
            with self.assertRaises(ValueError):
                demand.read(mutated, steps)

    def test_help_races(self):
        from . import model
        model.check("one", module="Assist")
        model.check("repeated", "sent = 2", module="Assist")
        model.check("copy", "received = TRUE", module="Assist")

    def test_offer_checks(self):
        from . import offer
        rows = Path(__file__).with_name("offer.jsonl").read_text().splitlines()
        steps = offer.plan(False)
        groups = offer.read(rows, steps)
        self.assertEqual(len(groups), 10)
        for key, value in (("variant", "assist"), ("reused", 999), ("selected", [0]*100)):
            bad = json.loads(rows[0])
            bad[key] = value
            with self.assertRaises(ValueError):
                offer.read([json.dumps(bad), *rows[1:]], steps)
