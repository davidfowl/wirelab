"""Retain the competing-take, chaining and simultaneous-home controls."""
from unittest.mock import patch

from bench.scale.rattle_watches import model


if __name__ == "__main__":
    with patch.object(model, "__file__", __file__):
        model.check("normal", "Follow")
        model.check("chain", "Follow", ('phase = "extra"', "attempts = 2"))
        model.check("stale", "Follow", ('phase = "extra"', "helper = 0"))
        model.check("ignore", "Follow", ('phase = "first"', "ignored = TRUE"))
