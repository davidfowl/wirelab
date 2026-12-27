import unittest

from .build import instrument
from .check import HERE, read, validate


class Replay(unittest.TestCase):
    def test_client_barrier(self):
        source = (HERE.parents[1] / "scale/main.go").read_text()
        result = instrument(source)
        self.assertLess(result.index("wall :="), result.index('Println("done")'))
        self.assertLess(result.index('Println("done")'), result.index("sort.Slice"))
        for changed in (source + source, source.replace("wall :=", "elapsed :=")):
            with self.assertRaises(ValueError):
                instrument(changed)

    def test_window_controls(self):
        rows = read(HERE, "windows.jsonl")
        for changed in (rows[:-1], [*rows, rows[-1]], [rows[0], rows[2], *rows[2:]]):
            with self.assertRaises(ValueError):
                validate(changed, False)
        for change in (dict(requests=1), dict(processes=5), dict(outer_ns=0),
                       dict(residual_ns=100), dict(user_ticks=0, system_ticks=0),
                       dict(run_ns=0, residual_ns=rows[1]["cpu_ns"]), dict(slices=0),
                       dict(p99_us=0), dict(samples=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate([rows[0], rows[1] | change, *rows[2:]], False)

    def test_profile_controls(self):
        rows = read(HERE, "samples.jsonl")
        row = rows[1]
        for change in (dict(workers=[]), dict(samples=row["samples"] + 1),
                       dict(groups=row["groups"] | {"send": -1}), dict(cpu_ns=1)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate([rows[0], row | change, *rows[2:]], True)
        # A consistent relabelling of a stack is invisible after aggregation.
        groups = row["groups"].copy()
        groups["parse"], groups["send"] = groups["send"], groups["parse"]
        self.assertNotEqual(groups, row["groups"])
        validate([rows[0], row | dict(groups=groups), *rows[2:]], True)
