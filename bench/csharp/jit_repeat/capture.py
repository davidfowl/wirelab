"""Collect native .NET JIT records outside the shipping store and ordinary timings."""
import json
import os
from pathlib import Path
import sys

from bench.csharp.early_tier.run import (CLIENT, COUNT, OPEN, PORT, SIZE, SPARE, WINDOWS,
                                        digest, pins, run, server, store)
from bench.scale.kestrel.dated.report import require

# First three use the Session pair. Last uses the Watch pair.
ORDER = ("stock", "early", "stock", "early")


def capture(root, client, folder, index):
    require(__debug__ and digest(client) == CLIENT, "enable assertions and use the pinned driver")
    require(not any(k.lower().startswith(("dotnet_tier", "complus_tier", "dotnet_system_net_sockets",
                                          "dotnet_jit", "complus_jit")) for k in os.environ),
            "unexpected tier or socket override")
    require(0 <= index < len(ORDER), "launch number")
    ids = pins(root)
    arm = ORDER[index]
    target = root / arm / "Store.dll"
    config = json.loads(target.with_suffix(".runtimeconfig.json").read_text())
    require(config["runtimeOptions"]["configProperties"]["System.GC.Server"] is True, "server GC")
    folder.mkdir(parents=True)
    csv, summary = folder / "time.csv", folder / "summary.txt"
    env = dict(os.environ, DOTNET_JitTimeLogCsv=str(csv), DOTNET_JitDisasmSummary="1",
               DOTNET_JitStdOutFile=str(summary))
    with server(["dotnet", str(target), str(PORT), str(OPEN + SPARE)], PORT, env=env) as proc:
        store(PORT, bytes(range(256)) * (SIZE // 256))
        cuts = [csv.stat().st_size]
        windows = []
        for warm in WINDOWS:
            stats = run(client, PORT, proc.pid, False, workload=(SIZE, OPEN, warm, COUNT))
            cuts.append(csv.stat().st_size)
            windows.append(dict(warm=warm, **stats))
        require(proc.poll() is None, "server exited")
    require(pins(root) == ids and digest(client) == CLIENT, "artifacts changed")
    row = dict(arm=arm, index=index, ids=ids, client=CLIENT, cuts=cuts, windows=windows,
               csv=digest(csv), summary=digest(summary))
    (folder / "launch.json").write_text(json.dumps(row, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    capture(*(Path(arg).resolve() for arg in sys.argv[1:4]), int(sys.argv[4]))
