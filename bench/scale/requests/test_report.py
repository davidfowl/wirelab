import json
import unittest

from .report import check, metrics, read
from .run import CASES


def trial(case):
    mode, size, count = CASES[case]
    dial = 10 if mode == "churn" else 0
    put = 20 if size else 0
    samples = [dict(dial=dial, put=put, get=30, total=dial+put+30) for _ in range(count)]
    return dict(round=1, server="Go", case=case, samples=samples, cpu_ns=2000*count,
                status="ok", wall_ns=count*100, sampled_kib=[41], before_kib=20, warm_kib=40, end_kib=39)


class RequestReport(unittest.TestCase):
    def test_cpu_is_per_http_response(self):
        for case in CASES:
            row = trial(case)
            check(row)
            rate = metrics(row)
            upload = CASES[case][1] != 0
            self.assertEqual(rate["cpu_us"], 1 if upload else 2)
            self.assertEqual(rate["rps"], (2 if upload else 1)*1e7)
            self.assertEqual(rate["peak"], 41/1024)

    def test_dial_cannot_replace_upload(self):
        for case in ("fixed-1MiB", "chunked-16MiB", "churn"):
            row = trial(case)
            sample = row["samples"][-1]
            sample["put"], sample["dial"] = sample["dial"], sample["put"]
            with self.assertRaisesRegex(ValueError, "connection setup"):
                check(row)

    def test_incomplete_timings(self):
        row = trial("short")
        for bad in (dict(wall_ns=1), dict(sampled_kib=[0]), dict(samples=row["samples"][:-1]),
                    dict(cpu_ns=0), dict(status="operation failed")):
            with self.assertRaises(ValueError):
                check(dict(row, **bad))
        row["samples"][0]["get"] += 1
        with self.assertRaisesRegex(ValueError, "disagree"):
            check(row)

    def test_matrix_preserves_failures(self):
        row = trial("churn")
        failed = dict(round=2, server="Go", case="churn", status="operation failed")
        lines = [json.dumps(row), json.dumps(failed)]
        def parse(data):
            return read(data, 2, ["churn"], ["Go"])
        self.assertEqual(len(parse(lines)), 2)
        for bad in (lines[:1], lines[::-1], lines + lines[:1], lines[:1]*2):
            with self.assertRaises(ValueError):
                parse(bad)
