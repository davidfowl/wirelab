"""Preserve all three deviations and their shortest ownership witnesses."""
from unittest.mock import patch

from bench.scale.rattle_watches import model


if __name__ == "__main__":
    with patch.object(model, "__file__", __file__):
        model.check("normal", "Neighbors")
        model.check("copy", "Neighbors", ("busy = {3}", "seats = {0, 1}"))
        model.check("alias", "Neighbors", ("lost = TRUE", "claim = 4"))
        model.check("any", "Neighbors", ("lost = TRUE", "claim = 4"))
