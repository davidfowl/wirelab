"""Require the all-guest control to earn a check on a remote turn."""
from unittest.mock import patch

from bench.scale.rattle_watches import model

if __name__ == "__main__":
    with patch.object(model, "__file__", __file__):
        model.check("local", "LocalProbe")
        model.check("previous", "LocalProbe", ('previous = "neighbor"', "earned = TRUE"))
        model.check("skip", "LocalProbe", ('previous = "home"', "earned = FALSE"))
        model.check("stale", "LocalProbe", ('previous = "miss"', "earned = TRUE"))
        model.check("priority", "LocalProbe", ('path = "neighbor"', "skipped = TRUE"))
