"""Keep concrete witnesses for a repeated miss and a false spare hint."""
from unittest.mock import patch

from bench.scale.rattle_watches import model


if __name__ == "__main__":
    with patch.object(model, "__file__", __file__):
        model.check("normal", "Probe")
        model.check("retry", "Probe", ("probes = 1", "visits = 0", "earned = TRUE"))
        model.check("spare", "Probe", ("spare = TRUE",))
        model.check("bypass", "Probe", ("skipped = TRUE",))
