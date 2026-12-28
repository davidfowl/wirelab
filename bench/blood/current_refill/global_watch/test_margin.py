"""A throughput result cannot borrow another arm's wins or omit other gates."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch
import unittest

from . import margin, test_scale

HERE = Path(__file__).parent


def hot():
    return {arm: test_scale.rates(*([12 if arm[0] == "floating" else 10] * 5))
            for arm in margin.hot.ORDER}


class Margin(unittest.TestCase):
    def test_strict(self):
        for a, b in (((1, 4, 7), (2, 3, 8)), ((6, 5, 1), (5, 12, 0.5))):
            ok, _, threshold, _ = margin.paired(test_scale.rates(*a), test_scale.rates(*b))
            self.assertFalse(ok)
            for multiplier, expected in ((threshold * 0.999, False), (threshold * 1.001, True)):
                rows = test_scale.rates(*(v * multiplier for v in a))
                self.assertEqual(margin.paired(rows, test_scale.rates(*b))[0], expected)
        equal = test_scale.rates(1, 2, 3)
        self.assertFalse(margin.paired(equal, equal)[0])
        with self.assertRaisesRegex(ValueError, "rounds"):
            margin.paired({1: equal[1]}, equal)

    def test_same_configuration(self):
        with redirect_stdout(StringIO()):
            self.assertTrue(margin.check(test_scale.baseline(), hot()))
            groups = test_scale.baseline()
            groups[4, 100, "four"] = test_scale.rates(9, 19, 29)
            self.assertEqual(margin.scale.compare(groups, margin.scale.NORMAL), (False, {"two"}))
            self.assertFalse(margin.check(groups, hot()))
            for key, rows in ((("fixed", "spread"), test_scale.rates(14, 14, 14, 14, 14)),
                              (("floating", "single"), test_scale.rates(9, 9, 9, 9, 9))):
                skew = hot()
                skew[key] = rows
                self.assertFalse(margin.check(test_scale.baseline(), skew))
            groups = test_scale.baseline()
            groups[4, 100, "two"] = test_scale.rates(11, 21, 31, cpu=20)
            self.assertFalse(margin.check(groups, hot()))

    def test_records(self):
        def reverse(file):
            return margin.replay(HERE/"floating-scale-reverse.jsonl", HERE/file, True)

        with redirect_stdout(StringIO()):
            self.assertFalse(margin.replay(HERE/"floating-scale.jsonl", HERE/"floating-hot.jsonl", False))
            self.assertFalse(reverse("floating-hot-repeat.jsonl"))
            with self.assertRaises(SystemExit):
                reverse("floating-hot-miss.jsonl")
            with patch.dict(margin.hot.PINS, floating="0"*64), self.assertRaisesRegex(ValueError, "schedule"):
                reverse("floating-hot-repeat.jsonl")
