"""Reproduce same-turn contention and preserve four ownership counterexamples."""
from unittest.mock import patch

from bench.scale.rattle_watches import model


if __name__ == "__main__":
    with patch.object(model, "__file__", __file__):
        model.check("shared", "Helper")
        model.check("copy", "Helper", ("turn = 2", 'finish = "none"'))
        model.check("stale", "Helper", ("turn = 2",))
        model.check("wrong", "Helper", ("slotRoom = 0", "busy = {2}"))
        model.check("alias", "Helper", ("workerId = 1", "busy = {2}"))
