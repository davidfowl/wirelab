"""Matched builds with timed interior thread observations and the §664 clocks."""
import json
import os
from pathlib import Path
import sys
import tempfile
from time import monotonic_ns
from unittest.mock import patch

from bench.csharp.early_tier.run import ORDER, pins
from bench.csharp.jit_window import capture as base
from bench.scale.kestrel.dated.report import require


original = base.measured


def observe(read, client, pid, warm):
    points = []
    bounds = []
    tasks = {}
    memory = base.driver.memory
    clock = base.process_clock(pid)

    def mark():
        if not bounds:
            result = read()
            bounds.append(monotonic_ns())
            return result
        bounds.append(monotonic_ns())
        return read()

    def poll(*args):
        if len(bounds) == 1:
            before = monotonic_ns() - bounds[0]
            cpu = clock()
            observed = []
            for key, (name, ran, wait, _) in base.driver.snapshot(pid).items():
                if name in (b".NET Tiered JIT", b"HTTP watch"):
                    role = "jit" if name == b".NET Tiered JIT" else "watch"
                    observed.append([tasks.setdefault(key, len(tasks)), role, ran, wait])
            points.append(dict(before=before, after=monotonic_ns() - bounds[0], cpu=cpu, tasks=observed))
        return memory(*args)

    with patch.object(base.driver, "memory", poll):
        stats = original(mark, client, pid, warm)
    return dict(span=bounds[1] - bounds[0], points=points, **stats)


def capture(root, hook, client):
    ids = pins(root)
    verify = lambda: [base.identity(root / arm, hook, client) for arm in ("stock", "early")]
    builds = verify()
    require(__debug__ and builds[0]["client"] == base.CLIENT and builds[0]["driver"] == base.DRIVER,
            "driver or assertions")
    require(not any(k.lower().startswith(("dotnet_tier", "complus_tier", "dotnet_system_net_sockets",
                                         "dotnet_jit", "complus_jit", "dotnet_startup_hooks"))
                    for k in os.environ), "unexpected overrides")
    base.GROUPS.update({"HTTP watch": "watch", "JIT probe": "probe"})
    for index, arm in enumerate(ORDER):
        command = ["dotnet", str(root / arm / "Store.dll"), str(base.PORT), str(base.OPEN + base.SPARE)]
        with tempfile.TemporaryDirectory() as tmp, patch.object(base, "measured", observe):
            row = base.trial(command, dict(os.environ), hook, Path(tmp), client)
        require(pins(root) == ids and verify() == builds, "build changed")
        print(json.dumps(dict(index=index, ids=ids, client=base.CLIENT, hook=builds[0]["hook"],
                              driver=base.DRIVER, arm=arm, **row), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    capture(*(Path(arg).resolve() for arg in sys.argv[1:]))
