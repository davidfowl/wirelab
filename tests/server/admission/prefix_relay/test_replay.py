import json
from pathlib import Path
import unittest

from .run import validate

HERE = Path(__file__).resolve().parent


class Trace(unittest.TestCase):
    def get(self, mode, language="csharp"):
        artifact = json.loads((HERE / (language + ".json")).read_text())
        row, = (r for r in artifact["runs"] if r["mode"] == mode)
        validate(row, language)
        return row

    def test_wire(self):
        for mode, key in (("hold", "fresh"), ("forward", "upstream"), ("forward", "same")):
            row = self.get(mode)
            event, = (e for e in row["events"] if e[0] == key)
            event[2] = event[2][2:]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "request bytes"):
                validate(row, "csharp")

    def test_early_close(self):
        for language in ("csharp", "blood"):
            row = self.get("hold", language)
            times = {e[0]: e for e in row["events"]}
            times["retired"][1] = times["waiter_sent"][1]
            with self.assertRaisesRegex(ValueError, "early EOF"):
                validate(row, language)

    def test_missing_settle(self):
        row = self.get("forward")
        times = {e[0]: e for e in row["events"]}
        times["quiet"][1] = times["waiter_sent"][1]
        with self.assertRaisesRegex(ValueError, "short silence"):
            validate(row, "csharp")

    def test_duplicate(self):
        row = self.get("forward")
        i = next(i for i, e in enumerate(row["events"]) if e[0] == "same")
        row["events"].insert(i, row["events"][i])
        with self.assertRaisesRegex(ValueError, "wrong events"):
            validate(row, "csharp")

    def test_distinct_second(self):
        row = self.get("hold")
        events = {e[0]: e for e in row["events"]}
        events["second"][2] = events["admitted"][2]
        with self.assertRaises(AssertionError):
            validate(row, "csharp")

    def test_no_second_on_stale(self):
        row = self.get("stale")
        row["events"][-3][0] = "second"
        with self.assertRaisesRegex(ValueError, "no stale failure"):
            validate(row, "csharp")

    def test_exact_tick(self):
        row = self.get("hold")
        events = {e[0]: e for e in row["events"]}
        events["retired"][1] = events["upstream"][1] + 99_000_000
        with self.assertRaisesRegex(ValueError, "early EOF"):
            validate(row, "csharp")
        events["retired"][1] += 1
        validate(row, "csharp")

    def test_reply_lines(self):
        row = self.get("hold")
        first, = (e for e in row["events"] if e[0] == "first")
        first[2] = first[2].replace("0d0a", "0a")
        with self.assertRaisesRegex(ValueError, "wrong head boundaries"):
            validate(row, "csharp")
