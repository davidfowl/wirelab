"""Run identical GET schedules with the client write side held or closed."""
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryFile
from time import process_time_ns
from unittest.mock import patch

from ..confirmed_queue import compressed
from ..announced_turn.capture import listener, require, run
from .build import CONTROL

PAIR = "overlap"


def trial(binary, delay, close):
    # Reuse the original client schedule, including all independent second GETs.
    ports = []
    resources = {}
    clock = None
    with TemporaryFile() as log:
        @contextmanager
        def recorded(program):
            nonlocal clock
            with listener(program, output=log) as (proc, port):
                clock = run.process_clock(proc.pid)
                resources["pss"] = [run.memory(proc.pid, "smaps_rollup", "Pss")]
                yield proc, port
                resources["server_ns"] = clock() - resources["server_ns"]
                resources["client_ns"] = process_time_ns() - resources["client_ns"]
                resources["pss"].append(run.memory(proc.pid, "smaps_rollup", "Pss"))

        class Client(run.Client):
            def __init__(self, port):
                if not ports:
                    resources.update(server_ns=clock(), client_ns=process_time_ns())
                super().__init__(port)
                ports.append(self.peer.getsockname()[1])

        with patch.object(compressed, "listener", recorded), patch.object(run, "Client", Client):
            result = compressed.trial(binary, delay, close)
        log.seek(0)
        events = []
        require(len(ports) == len(set(ports)) == 16, "ambiguous peers")
        for line in log:
            tag, *fields = line.decode().split()
            nums = list(map(int, fields))
            if tag == "A":
                nums[2] = ports.index(nums[2]) if nums[2] in ports else -1
            events.append([tag, *nums])
    return dict(result, **resources, events=events)


def cases(order):
    if order in ("control", "candidate"):
        arm = CONTROL if order == "control" else PAIR
        return [(arm+"_trace", delay, False) for delay in (0, 15)]
    require(order in ("first", "reverse"), "unknown order")
    block = [(arm, delay, close) for close in (False, True) for delay in (0, 15) for arm in (CONTROL, PAIR)]
    return block if order == "first" else block[::-1]


if __name__ == "__main__":
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "enable assertions and use CPUs 0,1")
    failed = False
    for arm, delay, close in cases(sys.argv[2]):
        binary = Path(sys.argv[1]).resolve()/arm/"blood"
        digest = sha256(binary.read_bytes()).hexdigest()
        row = dict(arm=arm, delay=delay, close=close, sha256=digest, **trial(binary, delay, close))
        print(json.dumps(row, separators=(",", ":")), flush=True)
        # Keep the original score, including missing announced replies.
        failed |= not compressed.check(row, (arm, delay), digest)
    sys.exit(int(failed))
