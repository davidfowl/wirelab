"""Compare both timing gates on the same nanoseconds, then replay worker choices."""
import unittest

from . import trace

CROWD, WINDOW, QUIET = 100_000_000, 700_000_000, 1_000_000_000
MINE = 2 * QUIET


def sample(age, stage=0, *, slot=0, moved=MINE, limit=CROWD):
    return (slot, MINE, MINE + age, moved, limit, int(age < limit), stage)


class TraceTests(unittest.TestCase):
    def test_lean_boundaries(self):
        # A later load of moved can see a stamp newer than the worker's clock.
        cases = [
            (sample(CROWD, moved=0), (CROWD, CROWD, 0)),
            (sample(CROWD, moved=MINE - 1), (CROWD, CROWD, 0)),
            (sample(CROWD - 1), (QUIET, QUIET, 0)),
            (sample(CROWD), (CROWD, WINDOW, 1)),
            (sample(CROWD, moved=MINE + 1), (QUIET, QUIET, 0)),
            (sample(WINDOW - 1), (CROWD, WINDOW, 1)),
            (sample(WINDOW), (CROWD, WINDOW, 0)),
            (sample(WINDOW, moved=MINE + WINDOW + 1), (QUIET, QUIET, 0)),
        ]
        self.assertEqual(trace.decisions([event for event, _ in cases]), [v for _, v in cases])

    def test_interleaved_choices(self):
        current = [sample(CROWD, 1), sample(CROWD, 1, slot=7),
                   sample(CROWD + 1, 2), sample(CROWD + 2, 3, slot=7)]
        # An eligible worker can still lose the queue or rank check.
        window = [sample(CROWD, limit=WINDOW), sample(WINDOW, limit=WINDOW),
                  sample(WINDOW + 1, 1, limit=WINDOW)]
        self.assertEqual(trace.check([dict(policy="current", events=current),
                                      dict(policy="window", events=window)]), [
            dict(samples=4, changed_limit=4, changed_gate=4, first=2, rescued=1, retired=1),
            dict(samples=3, changed_limit=3, changed_gate=1, first=1, rescued=0, retired=0),
        ])

    def test_wrong_policy_even_when_gates_agree(self):
        with self.assertRaisesRegex(ValueError, "wrong threshold"):
            trace.check([dict(policy="window", events=[sample(WINDOW)])])

    def test_reject_inconsistent_stages(self):
        first, final = sample(CROWD, 1), sample(CROWD + 1, 3)
        for events, message in [
            ([sample(CROWD, 4)], "worker or stage"),
            ([sample(CROWD, slot=8)], "worker or stage"),
            ([sample(CROWD, 1, limit=WINDOW)], "timing gate"),
            ([first[:-2] + (1, 0)], "timing gate"),
            ([final], "matching first"),
            ([first, sample(CROWD, 2, slot=1)], "matching first"),
            ([first, sample(CROWD), final], "matching first"),
            ([first, final, sample(WINDOW)], "after a final read"),
            ([sample(WINDOW), first], "idle order"),
        ]:
            with self.subTest(events=events), self.assertRaisesRegex(ValueError, message):
                trace.check([dict(policy="current", events=events)])
