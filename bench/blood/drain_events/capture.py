"""Use §661 clients and align native events to their monotonic epoch."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import monotonic_ns
from unittest.mock import patch

from ..drain_budget import capture as prior
from ..drain_budget.capture import require, run, writers
from ..drain_dispatch import capture as serial


def schedule(reverse):
    # Unmodified independent writers, then separate timestamped comparisons.
    cases = []
    for suffix in ("", "_wait", "_trace", "_delay"):
        for arm, delay in prior.order(False):
            cases.append((("fifo" if arm == "ack" else "fence") + suffix, delay))
    return cases[::-1] if reverse else cases


def observed(folder, arm, delay):
    epoch = None
    ports = []
    original = prior.listener

    def clock():
        nonlocal epoch
        t = monotonic_ns()
        if epoch is None:
            epoch = t
        return t

    class Client(run.Client):
        def __init__(self, port):
            super().__init__(port)
            ports.append(self.peer.getsockname()[1])

    with TemporaryFile() as trace:
        @contextmanager
        def recording(program):
            with original(program, output=trace) as child:
                yield child

        with (patch.object(prior, "listener", recording), patch.object(prior, "monotonic_ns", clock),
              patch.object(run, "Client", Client)):
            row = prior.observed(folder, arm, delay)
        require(len(ports) == len(set(ports)) == 16, "ambiguous mapping")
        trace.seek(0)
        events = []
        for line in trace:
            tag, *fields = line.decode().split()
            values = list(map(int, fields))
            if tag == "A":
                values[2] = ports.index(values[2]) if values[2] in ports else -1
            events.append([tag, *values])
    return dict(row, epoch=epoch, events=events)


def capture(folder, mode):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "assertions, CPUs 0,1")
    if mode in ("fifo_delay", "fence_delay"):
        row = observed(folder, mode, 0)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        return int(not writers.check(row))
    if mode not in ("events", "backwards"):
        with patch.object(serial, "ARM", "fence"):
            return serial.capture(folder, mode)
    failed = False
    for arm, delay in schedule(mode == "backwards"):
        trial = observed if arm.endswith(("_trace", "_delay")) else writers.trial
        row = trial(folder, arm, delay)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        failed |= not writers.check(row)
    return int(failed)


if __name__ == "__main__":
    sys.exit(capture(Path(sys.argv[1]).resolve(), sys.argv[2]))
