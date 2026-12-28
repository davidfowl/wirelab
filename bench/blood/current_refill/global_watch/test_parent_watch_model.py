"""Compare the caller's founder decision for every scheduling order."""
import unittest

from . import model


class ParentWatch(unittest.TestCase):
    def test_schedules(self):
        for mode in ("safe", "old"):
            with self.subTest(mode=mode):
                model.check(mode, module="ParentWatch")
        for mode, starts in (("newDelayed", "<<7>>"), ("oldDelayed", "<<>>")):
            with self.subTest(mode=mode):
                model.check(mode, "workers = 8", "forks = 3", "done = {7}",
                            "childRan = FALSE", f"starts = {starts}", module="ParentWatch")
        model.check("odd", "workers = 5", "forks = 4", "todo = {}", "starts = <<4>>",
                    module="ParentWatch")

    def test_faults(self):
        for mode, terms in (
            ("both", ("workers = 2", "todo = {}", "forks = 1")),
            ("missing", ("workers = 1", "todo = {}", "starts = <<>>")),
            ("truncate", ("workers = 3", "forks = 1", "done = {}")),
            ("swap", ("workers = 2", "caller = 0")),
            ("joinFirst", ("workers = 2", "forks = 1", "childRan = FALSE", "done = {}")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="ParentWatch")
