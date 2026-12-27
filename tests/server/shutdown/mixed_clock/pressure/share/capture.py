"""Compare the whole listener at three Linux nice values during real builds."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
from unittest.mock import patch

from ...runtime_async.report.capture import affinity, identity, shutdown, stop

LEVELS = (0, 6, 9)


def plan(reverse):
    controls = [(False, 0), *((True, n) for n in LEVELS)]
    rotations = [LEVELS[i:] + LEVELS[:i] for i in range(len(LEVELS))]
    loaded = [(True, n) for group in rotations for n in group]
    if reverse:
        controls.reverse()
        loaded.reverse()
    return [("before", *v) for v in controls] + [("during", *v) for v in loaded] + [
        ("after", *v) for v in reversed(controls)]


def priorities(pid, jobs):
    # A snapshot before stop cannot identify future writer threads.
    values = Counter()
    departed = 0
    for path in Path(f"/proc/{pid}/task").iterdir():
        try:
            values[os.getpriority(os.PRIO_PROCESS, int(path.name))] += 1
        except ProcessLookupError:
            departed += 1
    return dict(client=os.getpriority(os.PRIO_PROCESS, 0), server=os.getpriority(os.PRIO_PROCESS, pid),
                compilers={name: os.getpriority(os.PRIO_PROCESS, proc.pid) if proc.poll() is None else None
                           for name, proc in jobs.items()},
                threads=sorted(values.items()), departed=departed)


def run(plain, traced, tree, graph, reverse):
    cpus = sorted(os.sched_getaffinity(0))[:2]
    apps = [plain, traced]
    pins = list(map(identity, apps))
    if len(cpus) < 2 or pins[0] == pins[1] or os.getpriority(os.PRIO_PROCESS, 0) != 0:
        raise ValueError("need two CPUs, normal priority and distinct adapter builds")
    order = plan(reverse)
    controls = iter(item for item in order if item[0] != "during")
    loaded = iter(item for item in order if item[0] == "during")
    attempts = 0

    def place(_app, cpu, _other, jobs):
        nonlocal attempts
        phase, diagnostic, level = next(loaded if jobs else controls)
        if cpu != cpus[0]:
            raise ValueError("wrong CPU")
        if jobs:
            attempts += 1
        launch, pause = shutdown.child, shutdown.pause
        snapshot = {}

        def child(command, port, **kw):
            return launch(["nice", "-n", str(level), *command], port, **kw)

        def barrier(proc, sock, reader, kind, index):
            pause(proc, sock, reader, kind, index)
            if index == 3:
                snapshot.update(priorities(proc.pid, jobs))

        with patch.object(shutdown, "child", child), patch.object(shutdown, "pause", barrier):
            row = stop(apps[diagnostic], cpu, cpu, jobs, diagnostic)
        return dict(host=pins[diagnostic], level=level, priority=snapshot,
                    free=shutil.disk_usage(tree).free, **row)

    indices = {phase: tuple(0 for p, _, _ in order if p == phase) for phase in affinity.PLAN}
    with patch.object(affinity, "PLAN", indices), patch.object(affinity, "stop", place):
        passed = affinity.run(plain, tree, graph, until_exit=True)
    current = list(map(identity, apps))
    affinity.emit(dict(hosts=current, reverse=reverse, loaded_attempts=attempts))
    return passed and current == pins and attempts == len(indices["during"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plain", "traced", "tree", "graph"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("set DOTNET_PROCESSOR_COUNT=2")
    ok = run(args.plain.resolve(), args.traced.resolve(), args.tree.resolve(),
             json.loads(args.graph.read_text()), args.reverse)
    raise SystemExit(int(not ok))
