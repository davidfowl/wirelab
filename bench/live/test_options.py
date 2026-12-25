"""Keep the default mixed run usable independently of the optional full run."""
from contextlib import redirect_stderr
from io import StringIO
import unittest

from bench.live.__main__ import parse_options


class LiveOptions(unittest.TestCase):
    def test_fill_is_optional(self):
        hosts = ["csharp", "blood", "rattle"]
        self.assertFalse(parse_options(hosts).fill)
        self.assertTrue(parse_options(["--fill", *hosts]).fill)

    def test_invalid_load(self):
        for option, value in (("--streams", 0), ("--event-ms", -1), ("--events", 1),
                              ("--slots", 7), ("--poll-ms", 0), ("--grace-ms", 0)):
            with self.subTest(option=option), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                parse_options(["blood", option, str(value)])
            self.assertEqual(error.exception.code, 2)
