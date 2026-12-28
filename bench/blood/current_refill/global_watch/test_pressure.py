"""Check the scope of registration reuse in the generated watch."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest

from . import balance, build, model, pressure, pressure_calls, reservation, test_storage, test_turn

HERE = Path(__file__).parent


class Pressure(unittest.TestCase):
    def test_schedules(self):
        model.check("safe", module="Pressure")
        model.check("cache", "live = FALSE", "held = TRUE", module="Pressure")
        model.check("edge", "live = TRUE", "held = FALSE", module="Pressure")
        model.check("ignore", "drains = 1", "before = 0", "held = TRUE", module="Pressure")
        model.check("witness", "drains = 1", "live = TRUE", "held = TRUE", module="Pressure")

    def test_bound(self):
        subprocess.run(["lean", "-DwarningAsError=true", HERE / "Pressure.lean"], check=True)

    def test_placement(self):
        base = reservation.guard(balance.balance(build.candidate(test_storage.original("room"))))
        src = pressure.reuse(base)
        fn = test_turn.boundary.function
        query = "waiting_peer(listener, mut state)"
        self.assertEqual(src.count(query), 2)
        outer = fn(src, "grouped_room")
        self.assertLess(outer.index(query), outer.index("listener.room.table.with"))
        inner = fn(src, "coordinated")
        self.assertLess(inner.index("history(dir)"), inner.index(query))
        self.assertLess(inner.index(query), inner.index("reserve_turn("))
        for name in ("keep_watch", "close_watch"):
            body = fn(src, name)
            self.assertLess(body.index("release_pressure("), body.index("hand_back("))
        self.assertEqual(fn(base, "reserve_turn"), fn(src, "reserve_turn"))
        self.assertEqual(fn(base, "elect"), fn(src, "elect"))
        with self.assertRaises(ValueError):
            pressure.reuse(src)

    def test_traces(self):
        rows = (HERE / "pressure-calls.jsonl").read_text().splitlines()
        partial = (HERE / "pressure-incomplete.jsonl").read_text().splitlines()
        self.assertEqual(len(partial), 5)
        with redirect_stdout(StringIO()):
            pressure_calls.replay(rows)
            with self.assertRaisesRegex(ValueError, "incomplete syscall capture"):
                pressure_calls.replay(partial)
            for key, value in (("sha256", "changed"), ("reused", 511), ("closed", [1])):
                changed = dict(json.loads(rows[0]), **{key: value})
                with self.assertRaises(ValueError):
                    pressure_calls.replay([json.dumps(changed), *rows[1:]])
