"""Lose the controller while changing between RC10 and RC11, with the drivers used for RC10."""
import json
from pathlib import Path
import sys

from evidence.server_build.b9923a21.rollout import backlog, cancellation, paced_loss, pressure
from . import run

CHECKS = dict(pressure=pressure, backlog=backlog, steady=paced_loss)
for module in (pressure, paced_loss):
    module.targets = run.targets
cancellation.RC = Path(__file__).resolve().parents[1]
cancellation.REVISION = run.RC11


if __name__ == "__main__":
    name = sys.argv.pop(1)
    if name == "cancellation":
        print(json.dumps(cancellation.run(Path(sys.argv[1])), indent=2))
    else:
        module = CHECKS[name]
        rows = pressure.main(module.capture, module.validate, __doc__)
        if name == "backlog" and not all(backlog.check_queue(row) for row in rows):
            # The kernel did not confirm the listen limit. Everything else passed.
            raise SystemExit(3)
