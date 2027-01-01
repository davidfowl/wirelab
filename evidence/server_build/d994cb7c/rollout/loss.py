"""Lose the controller while changing between RC10 and RC11, with the drivers used for RC10."""
from contextlib import contextmanager
import json
from pathlib import Path
import sys
from unittest.mock import patch

from evidence.server_build.b9923a21.rollout import backlog, cancellation, paced_loss, pressure
from . import run

CHECKS = dict(pressure=pressure, backlog=backlog, steady=paced_loss)


@contextmanager
def pair():
    # Only for the length of a call. RC10's own replays keep their builds.
    with patch.object(pressure, "targets", run.targets), patch.object(paced_loss, "targets", run.targets), \
            patch.multiple(cancellation, RC=Path(__file__).resolve().parents[1], REVISION=run.RC11):
        yield


def validate(name, rows):
    with pair():
        return CHECKS[name].validate(rows)


def main(name):
    if name == "cancellation":
        print(json.dumps(cancellation.run(Path(sys.argv[1])), indent=2))
        return
    rows = pressure.main(CHECKS[name].capture, CHECKS[name].validate, __doc__)
    if name == "backlog" and not all(backlog.check_queue(row) for row in rows):
        # The kernel did not confirm the listen limit. Everything else passed.
        raise SystemExit(3)


if __name__ == "__main__":
    with pair():
        main(sys.argv.pop(1))
