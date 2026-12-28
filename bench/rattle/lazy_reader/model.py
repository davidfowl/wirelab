"""Retain the ownership, read-ahead and short-reader controls."""
from unittest.mock import patch

from bench.scale.rattle_watches import model


if __name__ == "__main__":
    with patch.object(model, "__file__", __file__):
        model.check("normal", "Reader")
        model.check("copy", "Reader", ("parked = {0, 1}", "jobs = "))
        model.check("swap", "Reader", ("pending = ", "visits = "))
        model.check("drop", "Reader", ("size = ", "pending = "))
        model.check("forget", "Reader", ("visits = ", "size = "))
