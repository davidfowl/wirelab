"""Offline controls for the optional final counter report."""
from unittest import TestCase

from tests.library.outcomes import OUTCOMES
from . import outcomes


def report(names):
    return b"".join(f"total {name} 0\n".encode() for name in names) + b"stopped\n"


class Drain(TestCase):
    def test_every_counter_including_zero(self):
        native = report(OUTCOMES)
        dotnet = report((*OUTCOMES, "HandlerTimeout"))
        for name in ("Rattle", "Blood", "C#"):
            expected, other = (dotnet, native) if name == "C#" else (native, dotnet)
            totals = outcomes.parse(name, expected)
            self.assertEqual(sum(totals.values()), 0)
            self.assertEqual(len(totals), 11 if name == "C#" else 10)
            for bad in (other, b"stopped\n", expected[:-1], expected + b"stopped\n",
                        expected.replace(b"Completed", b"Rejected"),
                        expected.replace(b"Completed", b"Missing"),
                        expected.replace(b" 0", b" -1"), expected.replace(b" 0", b" 1.0")):
                with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                    outcomes.parse(name, bad)

    def test_one_refusal_is_not_a_completion(self):
        totals = dict.fromkeys(OUTCOMES, 0)
        totals.update(Completed=7, Overloaded=1)
        outcomes.admission(totals)
        for altered in (dict(Completed=8, Overloaded=0), dict(Rejected=1), dict(Completed=6)):
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                outcomes.admission(totals | altered)

    def test_burst_and_steady_replies_are_lower_bounds(self):
        totals = dict.fromkeys(OUTCOMES, 0)
        totals.update(Completed=10, Overloaded=3, BodyTimeout=1)
        summary = dict(server="Blood", checked=5, refused=1, burst_checked=3, burst_refused=2)
        self.assertEqual(outcomes.reconcile(dict(summary, outcomes=totals)), totals)
        for altered in (dict(Completed=7), dict(Overloaded=2), dict(Rejected=False), dict(Cancelled=-1)):
            with self.subTest(altered=altered), self.assertRaises(ValueError):
                outcomes.reconcile(dict(summary, outcomes=totals | altered))
