"""Hold the task board on two CPUs and vary the driver's execution slots."""
from contextlib import contextmanager
from functools import partial
import json
import os
from pathlib import Path
import resource
import sys
from unittest.mock import patch

from .. import capture as board
from ..capture import ARMS, base, native, require, retained, run
from ...budget26.factors.capacity import capture as capacity
from ...budget26.factors.capacity.capture import MODES, PEERS, WAVES, pace

HERE = Path(__file__).parent
SERVER = {0, 1}


def schedule():
    with patch.object(capacity, "ARMS", ARMS):
        yield from capacity.schedule()


@contextmanager
def placement(mode):
    with patch.object(capacity, "SERVER", SERVER), capacity.placement(mode) as slots:
        yield slots


def quota():
    limit, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()
    require(limit != "max" and int(limit) == 4 * int(period), "expected four CPUs of quota")


def capture(root):
    require(__debug__ and os.sched_getaffinity(0) == SERVER
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "2", "server affinity or runtime")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD",
                                         "DOTNET_EVENTPIPE")) for k in os.environ), "runtime overrides")
    quota()
    pins = board.artifacts(root)
    with ((root / "trials.jsonl").open("x") as log, patch.object(base, "store", board.seed),
          patch.object(retained, "cycle", native.cycle), patch.object(retained, "WAVES", WAVES),
          patch.object(pace.clocks, "WAVES", WAVES),
          patch.object(pace.clocks, "summarize", partial(run.deadlines, lanes=PEERS))):
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm, mode in schedule():
            print(batch, arm, mode, flush=True)
            with placement(mode) as slots:
                row = dict(batch=batch, arm=arm, mode=mode, gomaxprocs=slots, processors=len(SERVER))
                try:
                    quota()
                    row.update(run.measure(root, arm, False, pins, PEERS))
                    quota()
                except Exception as error:
                    print(json.dumps(dict(row, failed=type(error).__name__)), file=log, flush=True)
                    raise
                print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    require(board.artifacts(root) == pins, "changed build")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    capture(Path(sys.argv[1]).resolve())
