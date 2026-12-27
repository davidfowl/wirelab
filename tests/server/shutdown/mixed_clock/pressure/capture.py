"""Compare co-located and split endpoints during the same two compiler actions."""
import argparse
import json
import os
from pathlib import Path
from unittest.mock import patch

from ..runtime_async.report.capture import affinity, identity, stop

# Client index, server index, diagnostic host. Both compilers use CPU index 0.
PAIR = ((0, 0, False), (0, 0, True),
        (0, 1, True), (0, 1, False),
        (1, 0, False), (1, 0, True))


def schedule(reverse):
    order = PAIR[::-1] if reverse else PAIR
    return [(phase, *placement) for phase in ("before", "during", "after")
            for placement in (order[::-1] if phase == "during" else order)]


def capture(plain, diagnostic, tree, graph, reverse):
    cpus = sorted(os.sched_getaffinity(0))[:2]
    apps = [plain, diagnostic]
    pins = list(map(identity, apps))
    if len(cpus) != 2 or pins[0] == pins[1]:
        raise ValueError("need two CPUs and distinct adapter builds")
    plan = schedule(reverse)
    trials = iter(plan)

    def place(_app, client, _other, jobs):
        phase, expected, server, traced = next(trials)
        if client != cpus[expected] or bool(jobs) != (phase == "during"):
            raise ValueError("unexpected placement")
        row = stop(apps[traced], client, cpus[server], jobs, traced)
        return dict(host=pins[traced], **row)

    indices = {p: tuple(c for phase, c, _, _ in plan if phase == p) for p in affinity.PLAN}
    with patch.object(affinity, "PLAN", indices), patch.object(affinity, "stop", place):
        passed = affinity.run(plain, tree, graph)
    current = list(map(identity, apps))
    affinity.emit(dict(hosts=current, reverse=reverse))
    return current == pins and passed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("plain", "diagnostic", "tree", "graph"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--reverse", action="store_true")
    args = parser.parse_args()
    if os.environ.get("DOTNET_PROCESSOR_COUNT") != "2":
        parser.error("use DOTNET_PROCESSOR_COUNT=2")
    passed = capture(args.plain.resolve(), args.diagnostic.resolve(), args.tree.resolve(),
                     json.loads(args.graph.read_text()), args.reverse)
    raise SystemExit(int(not passed))
