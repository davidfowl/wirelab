"""Check the watchdog's timed observation, offer and conditional transfer."""
import unittest

from . import model


class GuardStamp(unittest.TestCase):
    def test_schedules(self):
        model.check("safe", module="GuardStamp")
        for mode, terms in (
            ("fresh", ('owner = "guard"', "observed = 1", "now = 2", "changed = FALSE")),
            ("equal", ('owner = "guard"', "observed = 1", "changed = TRUE")),
            ("quick", ('owner = "aside"', 'phase = "refused"', "observed = 1", "since = 2", "worker = 5")),
            ("whole", ('owner = "aside"', 'phase = "refused"', "observed = 1", "since = 2", "worker = 6")),
            ("retry", ('owner = "guard"', "retry = TRUE", "offered = 0")),
            ("offer", ('owner = "guard"', "retry = TRUE", "offered = 2", "observed = 2")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="GuardStamp")

    def test_mutants(self):
        for mode, terms in (
            ("always", ('fault = "stale transfer"', 'owner = "guard"', "changed = TRUE")),
            ("outside", ('fault = "stale transfer"', 'owner = "guard"', "changed = TRUE")),
            ("clear", ('fault = "damaged refusal"', 'owner = "aside"', "since = 0")),
            ("early", ('owner = "guard"', "observed = 1", "now = 1")),
            ("zero", ('owner = "guard"', "observed = 0")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="GuardStamp")
