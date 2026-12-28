"""Check the local pop against a racing helper and an earlier watchdog read."""
import unittest

from . import model


class LocalPop(unittest.TestCase):
    def test_interleavings(self):
        model.check("safe", module="LocalPop")
        # Witness distinct holders and a legitimate miss when the watchdog
        # takes the refreshed watch before the helper acquires the mutex.
        model.check("pair", "held = <<2, 1>>", "fast = TRUE", module="LocalPop")
        model.check("reclaim", "observed = 1", 'owner = "guard"', "fast = TRUE",
                    "left = 1", "waiting = {}", "since = 0", module="LocalPop")

    def test_mutants(self):
        for mode, terms in (
            ("split", ('owner = "gap"', "missed = TRUE", "left = 1")),
            ("stale", ("fast = TRUE", 'owner = "aside"')),
            ("copy", ("held = <<1, 0>>", "left = 1")),
            ("lose", ("held = <<0, 0>>", "jobs = 1", "left = 0")),
            ("locked", ("inside = TRUE",)),
            ("slow", ("quick = FALSE", "fast = TRUE")),
            ("pending", ("offers = 1", "fast = TRUE")),
            ("fallback", ('owner = "local"', "quick = TRUE", "offers = 0", "left = 1")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="LocalPop")
