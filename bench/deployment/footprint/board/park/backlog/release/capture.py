"""Run the same listener comparison with a common earliest warmup."""
import json
import os
from pathlib import Path
import resource
import sys
from unittest.mock import patch

from ..capture import application, artifacts, base, key, phases, require, run, schedule, shared


def cycle(root, proc, ids, sample, readings):
    line = base.run.line
    observations = {}

    def status(driver):
        value = line(driver)
        mark, _, data = value.partition(" ")
        if mark == "connected":
            require(not observations, "duplicate dial barrier")
            observations["dial_ns"] = int(data)
        elif mark == "ready":
            release = json.loads(data)
            require(set(observations) == {"dial_ns"} and
                    set(release) == {"permit_ns", "released_ns", "dials"}, "warmup barrier")
            observations.update(release)
        else:
            return value
        return mark

    with patch.object(base.run, "line", status):
        group = phases.cycle(root, proc, ids, sample, readings)
    return dict(group, limit=proc.backlog, **observations)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with (patch.object(shared, "artifacts", artifacts), patch.object(shared, "schedule", schedule),
          patch.object(shared, "application", application), patch.object(run, "key", key)):
        shared.capture(Path(sys.argv[1]).resolve(), cycle)
