import json
import unittest

from .report import COUNT, TRACE_COUNT, check, read
from .threads import attribute


class CpuTests(unittest.TestCase):
    def test_match_lifetime_and_name(self):
        a = {(1, 1, 1): (b"dotnet", 10), (1, 2, 1): (b".NET TP Worker", 20),
             (1, 3, 1): (b".NET Sockets", 50), (1, 4, 1): (b"other", 70)}
        b = {(1, 1, 1): (b"dotnet", 10), (1, 2, 1): (b".NET TP Worker", 60),
             (1, 3, 2): (b".NET Sockets", 51), (1, 4, 1): (b".NET Tiered JIT", 80)}
        self.assertEqual(attribute([1], a, b, 39),
                         dict(groups_ns={"pool": 40, "other": 0}, residual_ns=-1,
                              matched=2, renamed=1, lost=1, added=1))
        with self.assertRaisesRegex(ValueError, "backwards"):
            attribute([1], b, a, 20)
        with self.assertRaisesRegex(ValueError, "identity"):
            attribute([1, 2], a, b, 20)

    def test_matching_signed_residual(self):
        row = dict(round=1, server="C#", checked=COUNT, redials=402, cpu_ns=12, wall_ns=10,
                   p50_us=2, p99_us=5, groups_ns={"pool": 13}, residual_ns=-1,
                   matched=2, lost=0, renamed=1, added=2)
        check(row, 'time')
        for bad in (dict(calls={}), dict(checked=COUNT-1), dict(residual_ns=0),
                    dict(groups_ns={"pool": -1}, residual_ns=13), dict(p50_us=6)):
            with self.assertRaises(ValueError):
                check(dict(row, **bad), 'time')
        for redials in (397, 399, 400, 401, 403):
            check(dict(row, window=1, redials=redials), "matched")
        for redials in (396, 404):
            with self.assertRaisesRegex(ValueError, "replacements"):
                check(dict(row, window=1, redials=redials), "matched")
        lines = [json.dumps(dict(row, window=n)) for n in (1, 2, 3)]
        self.assertEqual(len(read(lines, 'age', 1)), 3)
        for data in (lines[:-1], lines[::-1], lines + lines[:1], lines[:1]*3):
            with self.assertRaises(ValueError):
                read(data, 'age', 1)

    def test_keep_tracing_separate(self):
        row = dict(round=1, server="C#", checked=TRACE_COUNT, redials=20, calls={"read": [10, 2]})
        check(row, "trace")
        for bad in (dict(cpu_ns=1), dict(calls={}), dict(calls={"read": [20, 21]}),
                    dict(checked=COUNT), dict(redials=-1)):
            with self.assertRaises(ValueError):
                check(dict(row, **bad), "trace")
