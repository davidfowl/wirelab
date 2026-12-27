"""Check the actual store entry tier before the uninstrumented comparison."""
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory

from bench.csharp import dispatch
from bench.csharp.early_tier.run import ARMS, OPEN, PORT, SIZE, SPARE, digest, pins, server
from bench.scale.kestrel.dated.report import require
from bench.scale.run import PATH, TIMEOUT, receive, request, store

HERE = Path(__file__).resolve().parent
HEADER = "; Assembly listing for method "
SESSION = HEADER + "Wire:Session(System.Threading.CancellationTokenSource,System.Func`1[ServerApplication]):this"
CASES = (3, SIZE)


def check_store(folder, size):
    payload = (bytes(range(256)) * (size // 256 + 1))[:size]
    cmd = ["dotnet", str(folder / "Store.dll"), str(PORT), str(OPEN + SPARE)]
    with TemporaryDirectory() as tmp:
        output = Path(tmp) / "jit.txt"
        env = dict(os.environ, DOTNET_JitDisasm="Session", DOTNET_JitDisasmAssemblies="Http11",
                   DOTNET_JitStdOutFile=str(output))
        with server(cmd, PORT, env=env):
            store(PORT, payload)
            with socket.create_connection(("127.0.0.1", PORT), TIMEOUT) as peer, peer.makefile("rb") as reader:
                for headers in (b"", b"Connection: close\r\n"):
                    peer.sendall(request(b"GET", PATH.encode(), headers))
                    receive(reader, 200, payload)
                require(reader.read(1) == b"", "closing GET")
        return [s for s in output.read_text().splitlines() if s.startswith(HEADER) and "Wire:Session(" in s]


def validate(row, arm, ids):
    require(row["arm"] == arm and row["ids"] == ids, "control identity")
    for size, case in zip(CASES, row["stores"], strict=True):
        first = next(iter(case["listings"]), "")
        require(size == case["bytes"] and first.startswith(SESSION), "Session listing")
        expected = (" (Tier0)", " (Instrumented Tier0)") if arm == "stock" else (" (FullOpts)",)
        require(first in (SESSION + tier for tier in expected), "first Session tier")
    for runtime, hold in zip(("default", "single"), row["dispatch"], strict=True):
        require((hold["runtime"], hold["phase"], hold["wait"]) == (runtime, "handler", "sync")
                and hold["probes"] == hold["complete"] == 8 and hold["pending"] == 0
                and hold["window_ms"] == 2000 and hold["observed_ms"] >= 2000, "callback")


def check(root):
    require(__debug__, "enable assertions")
    require(not any(k.lower().startswith(("dotnet_tier", "complus_tier", "dotnet_system_net_sockets",
                                          "dotnet_jit", "complus_jit")) for k in os.environ),
            "unexpected tier or socket override")
    ids = pins(root)
    for arm in ARMS:
        folder = root / arm
        require(digest(folder / "check/Http11.dll") == ids[arm], "dispatch library")
        config = json.loads((folder / "Store.runtimeconfig.json").read_text())
        require(config["runtimeOptions"]["configProperties"]["System.GC.Server"] is True, "server GC")
        stores = [dict(bytes=n, listings=check_store(folder, n)) for n in CASES]
        probes = [dispatch.measure(folder / "check/Inspect.dll", r, "handler", "sync", 8, 2000)
                  for r in ("default", "single")]
        row = dict(arm=arm, ids=ids, stores=stores, dispatch=probes)
        print(json.dumps(row, separators=(",", ":")), flush=True)
        validate(row, arm, pins(root))


def replay(path, ids):
    rows = list(map(json.loads, path.read_text().splitlines()))
    for arm, row in zip(ARMS, rows, strict=True):
        validate(row, arm, ids)


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve())
