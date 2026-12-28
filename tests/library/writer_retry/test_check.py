"""Controls for the translation from native observations to Vigil marks."""
from unittest import TestCase

from .check import judge, render


SAMPLE = """writer-retry zero empty 1 0 0 0
writer-end zero empty 0 0 1 0
writer-retry late empty 2 0 0 0
writer-end late empty 0 0 0 1
writer-retry zero data 1 0 0 0
writer-end zero data 0 0 1 0
writer-retry late data 2 0 0 0
writer-end late data 0 0 0 1
"""


class Replay(TestCase):
    def test_both_outcomes(self):
        self.assertEqual(judge(render(SAMPLE)).count("every property holds"), 4)

    def test_transport_signals(self):
        error = SAMPLE.replace("zero", "error")
        for server, output, label in (("blood", SAMPLE, "Blood zero"), ("csharp", error, "C# error")):
            with self.subTest(server=server):
                marks = render(output, server)
                self.assertIn(label, marks)
                self.assertEqual(judge(marks).count("every property holds"), 4)
                with self.assertRaisesRegex(ValueError, "missing or reordered"):
                    render(error if output == SAMPLE else SAMPLE, server)
                with self.assertRaisesRegex(ValueError, "original"):
                    judge(render(output.replace("late data 0 0 0 1", "late data 0 0 1 0"), server))

    def test_wrong_order(self):
        marks = render(SAMPLE)
        with self.assertRaisesRegex(ValueError, "order"):
            judge(marks.replace("data(0) 1", "empty(0) 1").replace("empty(0) 2", "data(0) 2"))

    def test_repeated_retry_order(self):
        # Leave the intended order in the exchange summary unchanged.
        output = SAMPLE.replace("writer-retry zero data", "writer-retry zero empty")
        with self.assertRaisesRegex(ValueError, "missing or reordered"):
            render(output)

    def test_incomplete_or_duplicate(self):
        for text in (SAMPLE.splitlines()[0], SAMPLE * 2, SAMPLE.replace("zero", "late"),
                     SAMPLE.replace("0 0 1 0", "0 0 1 1"), SAMPLE.replace("0 0 1 0", "0 0 0 0")):
            with self.subTest(text=text), self.assertRaises(ValueError):
                render(text)

    def test_reject_changes(self):
        for before, after, property_name in (
            ("zero empty 1 0 0 0", "zero empty 1 1 0 0", "refused"),
            ("late empty 2 0 0 0", "late empty 2 0 1 0", "refused"),
            ("zero data 1 0 0 0", "zero data 1 0 1 0", "refused"),
            ("zero empty 1 0 0 0", "zero empty 1 0 0 1", "no_work"),
            ("late empty 0 0 0 1", "late empty 1 0 0 1", "finished"),
            ("late empty 0 0 0 1", "late empty 0 1 0 1", "reuse"),
            ("late empty 0 0 0 1", "late empty 0 0 1 0", "original"),
        ):
            with self.subTest(after=after), self.assertRaisesRegex(ValueError, property_name):
                judge(render(SAMPLE.replace(before, after)))
