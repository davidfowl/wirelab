"""Use the pinned TLC and require three distinct counterexamples."""
from unittest.mock import patch
from bench.scale.rattle_watches import model


if __name__ == "__main__":
    with patch.object(model, "__file__", __file__):
        model.check("normal", "Head")
        model.check("early", "Head", ('step = "parked"', 'saved = {'))
        model.check("reset", "Head", ('step = "resumed"', 'offset = 0'))
        model.check("copy", "Head", ('step = "done"', 'saved = {1, 2}'))
