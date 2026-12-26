"""Change one .NET scheduling setting per process, keeping each binary fixed."""
import argparse
from contextlib import contextmanager
import csv
import gzip
import json
import os
from pathlib import Path

from ...idle_buffers.capacity.run import measure
from ...idle_buffers.input.adaptive.latency.capture import trial

MODES = {
    "default": {},
    "repeat": {},
    "nospin": {"DOTNET_ThreadPool_UnfairSemaphoreSpinLimit": "0"},
    "inline": {"DOTNET_SYSTEM_NET_SOCKETS_INLINE_COMPLETIONS": "1",
               "DOTNET_SYSTEM_NET_SOCKETS_THREAD_COUNT": "1"},
}


def schedule():
    # Each treatment occupies each position twice. Each directed adjacency
    # occurs twice within rounds. Relabel for the second four rounds.
    for labels in (tuple(MODES), ("inline", "repeat", "default", "nospin")):
        for shift in range(4):
            yield tuple(labels[(shift + i) % 4] for i in (0, 1, 3, 2))


@contextmanager
def setting(mode):
    if any(key.upper().startswith(("DOTNET_THREADPOOL", "COMPLUS_THREADPOOL",
                                   "DOTNET_SYSTEM_NET_SOCKETS", "COMPLUS_SYSTEM_NET_SOCKETS"))
           for key in os.environ):
        raise ValueError("remove inherited socket and thread pool settings")
    changes = MODES[mode]
    os.environ.update(changes)
    try:
        yield
    finally:
        for key in changes:
            del os.environ[key]


def run(work, timed):
    cpus = sorted(os.sched_getaffinity(0))[:4]
    if len(cpus) != 4 or not __debug__:
        raise ValueError("need four CPUs and assertions")
    print("client", cpus[:2], "server", cpus[2:], flush=True)
    output = (gzip.open(work / "timed.jsonl.gz", "xt", compresslevel=3) if timed else
              (work / "plain.csv").open("x", newline=""))
    with output as stream:
        writer = None
        for number, group in enumerate(schedule(), 1):
            for position, mode in enumerate(group, 1):
                print(number, position, mode, flush=True)
                with setting(mode):
                    if timed:
                        peers = trial(work / "timed", "stock", cpus)
                        print(json.dumps([number, position, mode, peers], separators=(",", ":")), file=stream)
                    else:
                        row = dict(round=number, position=position, mode=mode,
                                   **measure(work / "plain", "stock", 3, cpus))
                        if writer is None:
                            writer = csv.DictWriter(stream, row, lineterminator="\n")
                            writer.writeheader()
                        writer.writerow(row)
                stream.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--timed", action="store_true")
    args = parser.parse_args()
    run(args.work.resolve(), args.timed)
