"""One native binary. Only the argument for ServerOptions.Backlog differs."""
from contextlib import contextmanager
from itertools import permutations
import os
from pathlib import Path
import re
import resource
import sys
from unittest.mock import patch

from ...nginx import capture as shared
from ...nginx.capture import base, board, require, run
from ...nginx.phases import capture as phases

HERE = Path(__file__).parent
APP = "7d703de072943c7f3775df52072b050fd2ba5866eb7c95f686bc4e1153ab67c5"
ARMS = ("stock", "large", "repeat")


def schedule():
    for batch, order in enumerate(permutations(ARMS), 1):
        for arm in order:
            yield batch, arm


def limit(arm):
    require(arm in ARMS, "unknown listener")
    return 1024 if arm == "large" else 128


def key(arm, probe):
    require(arm in ARMS and not probe, "listener")
    return "board"


def validate(pins, probe=False, *, builds=ARMS):
    require(not probe and builds == ARMS and set(pins) == {"Http11.dll", "Apps.dll", "client", "board"}
            and pins["Apps.dll"] == APP and pins["Http11.dll"] == board.LIBRARY
            and len(set(pins.values())) == 4 and all(re.fullmatch("[0-9a-f]{64}", v)
                                                    for v in pins.values()), "builds")


def artifacts(root):
    folder = root / "stock-ordinary"
    pins = {name: base.digest(folder / name) for name in ("Http11.dll", "Apps.dll")}
    pins.update(client=base.digest(root / "client"), board=base.digest(folder / "app/Apps"))
    validate(pins)
    return pins


@contextmanager
def application(root, arm):
    app = root / "stock-ordinary/app/Apps"
    command = [app, str(base.PORT), "1024", str(limit(arm))]
    with base.port_lock(base.PORT), base.run.child(command) as proc:
        base.run.ready(proc)
        proc.backlog = int(base.run.line(proc))
        require(proc.backlog == limit(arm), "unexpected kernel cap")
        yield proc, base.identity(proc.pid)


def cycle(root, proc, ids, sample, readings):
    line = base.run.line
    times = []

    def status(driver):
        value = line(driver)
        if value.startswith("connected "):
            times.append(int(value.split()[1]))
            return "connected"
        return value

    # Adapt the new dial report to the original uninstrumented phase runner.
    with patch.object(base.run, "line", status):
        group = phases.cycle(root, proc, ids, sample, readings)
    require(len(times) == 1 and times[0] > 0, "driver clock")
    return dict(group, dial_ns=times[0], limit=proc.backlog)


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with (patch.object(shared, "artifacts", artifacts), patch.object(shared, "schedule", schedule),
          patch.object(shared, "application", application), patch.object(run, "key", key)):
        shared.capture(Path(sys.argv[1]).resolve(), cycle)
