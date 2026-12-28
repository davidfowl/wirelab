"""Check the reserved retirement decision against a rival departure."""
import unittest

from . import model


class NaturalVacancy(unittest.TestCase):
    def test_schedules(self):
        model.check("safe", module="NaturalVacancy")
        model.check("window", "before = TRUE", "epoch = 0", "seats = <<1, 0>>",
                    "reserved = TRUE", 'decision = "reseat"', module="NaturalVacancy")
        for mode, terms in (
            ("cancel", ('decision = "reseat"', "seats = <<1, 4>>", "full = FALSE")),
            ("dispatch", ('decision = "dispatch"', "seats = <<3, 4>>", "ready = TRUE")),
            ("owner", ("late = TRUE", "full = TRUE", "seats = <<4, 0>>", "contenders = {2}")),
            ("rival", ("late = TRUE", "full = TRUE", "seats = <<0, 4>>", "contenders = {1}")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, "reserved = FALSE", module="NaturalVacancy")

    def test_mutants(self):
        wrong = ('decision = "retire"', "seats = <<3, 0>>", "full = FALSE")
        for mode, terms in (
            ("always", wrong),
            ("early", (*wrong, "before = TRUE")),
            ("epoch", (*wrong, "epoch = 0")),
            ("forget", ('decision = "reseat"', "seats = <<3, 0>>")),
            ("ignore", ("ready = TRUE", 'decision = "retire"')),
            ("bypass", ("reserved = TRUE", "accepted = 2")),
            ("twice", ("seats = <<4, 4>>", "reserved = FALSE")),
        ):
            with self.subTest(mode=mode):
                model.check(mode, *terms, module="NaturalVacancy")
