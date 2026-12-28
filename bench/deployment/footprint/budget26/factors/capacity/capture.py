"""Change the paced driver's CPU set and Go parallelism independently."""
import argparse
from contextlib import contextmanager
from functools import partial
from itertools import permutations
import json
import os
from pathlib import Path
import resource
from unittest.mock import patch

from .. import run
from ..run import PEERS, WAVES, pace, require

HERE = Path(__file__).parent
ARMS = ("stock", "library2", "repeat")
SERVER = {0, 1, 2}
MODES = {"one": ({4}, 1), "wide": ({3, 4}, 1), "two": ({3, 4}, 2)}
PLACEMENTS = {"cpu3": ({3}, 1), "cpu4": ({4}, 1), "both": ({3, 4}, 1)}
CONFIGS = MODES | PLACEMENTS


def schedule(modes=MODES):
    # Rotate the sender order across the builds. Reverse it in even rounds.
    keys = tuple(modes)
    for batch, order in enumerate(permutations(ARMS), 1):
        for arm in order:
            shift = ((batch - 1) // 2 + ARMS.index(arm)) % len(keys)
            rotated = keys[shift:] + keys[:shift]
            for mode in (rotated if batch % 2 else rotated[::-1]):
                yield batch, arm, mode


@contextmanager
def placement(mode):
    cpus, procs = CONFIGS[mode]

    def command(cmd):
        return ["taskset", "-c", ",".join(map(str, sorted(cpus))), "env",
                f"WIRELAB_PERIOD={pace.clocks.INTERVAL_NS}ns", f"GOMAXPROCS={procs}", *cmd]

    with (patch.object(pace, "SERVER", SERVER), patch.object(pace, "DRIVER", cpus),
          patch.object(pace, "command", command)):
        yield procs


def capture(root, output, modes=MODES):
    require(__debug__ and os.sched_getaffinity(0) == SERVER
            and os.getenv("DOTNET_PROCESSOR_COUNT") == "3", "server affinity or runtime")
    require(not any(k.upper().startswith(("DOTNET_GC", "COMPLUS_", "MALLOC_", "LD_PRELOAD",
                                         "DOTNET_EVENTPIPE")) for k in os.environ), "runtime overrides")
    pins = run.artifacts(root)
    with (output.open("x") as log, patch.object(run.retained, "WAVES", WAVES),
          patch.object(pace.clocks, "WAVES", WAVES),
          patch.object(pace.clocks, "summarize", partial(run.deadlines, lanes=PEERS))):
        print(json.dumps(pins), file=log, flush=True)
        for batch, arm, mode in schedule(modes):
            print(batch, arm, mode, flush=True)
            with placement(mode) as procs:
                row = dict(batch=batch, arm=arm, mode=mode, gomaxprocs=procs, processors=3)
                try:
                    row.update(run.measure(root, arm, False, pins, PEERS))
                except Exception as error:
                    print(json.dumps(dict(row, failed=type(error).__name__)), file=log, flush=True)
                    raise
                print(json.dumps(row, separators=(",", ":")), file=log, flush=True)
    require(run.artifacts(root) == pins, "changed build")


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--placement", action="store_true", help="hold Go at one slot and vary CPU placement")
    args = parser.parse_args()
    capture(args.build.resolve(), args.output, PLACEMENTS if args.placement else MODES)
