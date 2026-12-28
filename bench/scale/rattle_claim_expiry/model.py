"""Use the historical jar pin and witness checks on the new state machine."""
from unittest.mock import patch

from bench.scale.rattle_watches import model


if __name__ == "__main__":
    # Keep the original expiry counterexample on its original model.
    model.check("expiry", "Leave", ("leaving = FALSE", "extra = TRUE"))
    with patch.object(model, "__file__", __file__):
        model.check("shared", "Claim")
        model.check("expiry", "Claim", ("extra = TRUE",))
        model.check("overbook", "Claim", ('worker = "detached"', "tail = 16"))
        model.check("stale", "Claim", ("lost = TRUE",))
        model.check("stall", "Claim", ("tick = 10", 'peer = "held"'))
