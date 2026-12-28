"""Match shared and separate CPUs around the unchanged public split trial."""
from argparse import ArgumentParser
from contextlib import contextmanager
import gzip
import json
import os
from pathlib import Path
import shlex
from unittest.mock import patch

from . import public
from .. import dispatch, split
from ..gates import require

MASKS = {"shared": ([0, 1], [0, 1]), "separate": ([0], [1])}
PINS = {f"{mode}-{n}": public.PIN for n in (1, 2, 4) for mode in MASKS}
COUNTERS = ("usage_usec", "nr_periods", "nr_throttled", "throttled_usec")
GROUP = Path("/sys/fs/cgroup")


def counters():
    values = dict(line.split() for line in (GROUP / "cpu.stat").read_text().splitlines())
    return {k: int(values[k]) for k in COUNTERS}


def affinity(pid):
    # Sample every live task, including the main thread. The client creates
    # its thread pool after this first sample and joins it before the last.
    masks = {tuple(sorted(os.sched_getaffinity(int(task.name))))
             for task in Path(f"/proc/{pid}/task").iterdir()}
    return sorted(map(list, masks))


def validate(name, info):
    client, server = MASKS[name.split("-")[0]]
    for end in ("before", "after"):
        require(info[end] == {"client": [client], "server": [server]}, "wrong placement")
    delta = info["cpu_delta"]
    require(set(delta) == set(COUNTERS) and all(type(v) is int and v >= 0 for v in delta.values())
            and delta["usage_usec"] > 0, "invalid cgroup counters")
    require(bool(info["cpu_max"]), "missing quota")


@contextmanager
def placed(original, name, info, program):
    client, _ = MASKS[name.split("-")[0]]
    with original(program) as (proc, port):
        saved = os.sched_getaffinity(0)
        try:
            os.sched_setaffinity(0, client)
            info["before"] = dict(client=affinity(os.getpid()), server=affinity(proc.pid))
            info["cpu_max"] = (GROUP / "cpu.max").read_text().strip()
            start = counters()
            try:
                yield proc, port
            finally:
                info["cpu_delta"] = {k: v - start[k] for k, v in counters().items()}
                info["after"] = dict(client=affinity(os.getpid()), server=affinity(proc.pid))
        finally:
            os.sched_setaffinity(0, saved)


def capture(binary, file, reverse):
    failed = False
    original = split.listener
    with public.hosts(binary.resolve()) as hosts, gzip.open(file, "xt") as stream:
        for name, traced in dispatch.order(reverse, PINS):
            mode, n = name.split("-")
            app = hosts[n].with_name("blood-" + name)
            mask = ",".join(map(str, MASKS[mode][1]))
            app.write_text(f'#!/bin/sh\nexec taskset -c {mask} {shlex.quote(str(hosts[n]))} "$@"\n')
            app.chmod(0o700)
            info = {}
            row = {}
            try:
                with patch.object(split, "listener", lambda program: placed(original, name, info, program)):
                    row = split.trial(app, traced, analyze=lambda trace: {"trace": trace})
                validate(name, info)
                failed |= not row["passed"]
            except (AssertionError, OSError, ValueError, RuntimeError, KeyError) as error:
                row["failure"] = repr(error)
                failed = True
            print(json.dumps(dict(name=name, sha256=public.PIN, traced=traced, placement=info, **row)),
                  file=stream, flush=True)
            print(name, traced, row.get("waiter_ms"), row.get("failure", row.get("passed")), flush=True)
    return int(failed)


def replay(file, reverse):
    with gzip.open(file, "rt") as stream:
        for line, (name, traced) in zip(stream, dispatch.order(reverse, PINS), strict=True):
            row = json.loads(line)
            require("failure" not in row and row["name"] == name and row["traced"] is traced,
                    "failed trial or wrong order")
            validate(name, row["placement"])
    return dispatch.replay(file, reverse, PINS)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if args.capture:
        raise SystemExit(capture(args.capture, args.file, args.reverse))
    raise SystemExit(replay(args.file, args.reverse))
