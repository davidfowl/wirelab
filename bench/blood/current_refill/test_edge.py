"""Keep the controls and the misses as part of the timing claim."""
from contextlib import redirect_stdout
import gzip
from io import StringIO
import json
from pathlib import Path
from unittest import TestCase

from . import dispatch, edge_check
from .test_split import wave

HERE = Path(__file__).parent


class Timing(TestCase):
    def test_errors_do_not_disable_order_checks(self):
        trace = wave()
        t = trace["waiter"]
        t.update(error="unexpected", connected=t["received"] + 10)
        with self.assertRaisesRegex(ValueError, "failed waiter"):
            dispatch.path(trace)

    def test_earliest_writer_need_not_have_the_smallest_floor(self):
        trace = wave()
        c = trace["clients"][0]
        # Make room by moving these two replies earlier. Keep the suffix
        # timestamps, so this client remains the earliest actual finisher.
        for i in range(2):
            c["sleep"][i][0] -= 900_000
            c["verified"][i] -= 900_000
            c["replies"][i+1] -= 900_000
        values = dispatch.path(trace)
        self.assertEqual(values["floor"], 961_000_000)
        self.assertEqual(values["excess"], 1_800_000)

    def test_dispatch_records(self):
        for name, expected, missed, floors in (("forward", 0, [], 0), ("reverse", 1, [0,1,2,4,5,6], 1)):
            path = HERE / f"dispatch-{name}.jsonl.gz"
            with redirect_stdout(StringIO()):
                self.assertEqual(dispatch.replay(path, name == "reverse"), expected)
            with gzip.open(path, "rt") as stream:
                rows = list(map(json.loads, stream))
            self.assertEqual([i for i, row in enumerate(rows) if not row["passed"]], missed)
            times = [dispatch.path(row["trace"]) for row in rows if "trace" in row]
            self.assertEqual(sum(t["floor"] >= dispatch.LIMIT for t in times), floors)
            for t in times:
                self.assertEqual(t["elapsed"] - t["tail"] >= dispatch.LIMIT,
                                 t["elapsed"] >= dispatch.LIMIT)

    def test_preserve_both_ordinary_aligned_misses(self):
        path = HERE / "edge-split.jsonl.gz"
        with redirect_stdout(StringIO()):
            self.assertEqual(dispatch.replay(path, False, dispatch.EDGE), 1)
        with gzip.open(path, "rt") as stream:
            rows = list(map(json.loads, stream))
        self.assertEqual([i for i, row in enumerate(rows) if not row["passed"]], [1, 2, 3])

    def test_both_coarse_misses(self):
        for name in ("forward", "reverse"):
            path = HERE / f"edge-{name}.jsonl.gz"
            with gzip.open(path, "rt") as stream:
                rows = list(map(json.loads, stream))
            for r, (arm, case) in zip(rows, edge_check.order(name == "reverse"), strict=True):
                edge_check.verify(r, arm, case)
                self.assertEqual(r["passed"], (arm, case) != ("coarse", "quiet"))
                if case in ("return", "planned", "paused"):
                    self.assertTrue(r["announced"])
            row = next(r for r in rows if r["case"] == "paused")
            row["reuse_send_ns"] = row["awake_ns"]
            with self.assertRaises(ValueError):
                edge_check.verify(row, row["arm"], "paused")
