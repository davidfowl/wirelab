"""Same stock file in all launches. Distinguish JIT counter deltas by phase."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import inspect
import json
import os
from pathlib import Path
import tempfile
from time import monotonic_ns, sleep
from unittest.mock import patch

from bench.csharp.early_tier.run import (
    CLIENT, COUNT, GROUPS, HOST, OPEN, PORT, SIZE, SPARE, WINDOWS,
    digest, process_clock, server, store,
)
from bench.csharp.jit_quiet.capture import sample
from bench.scale.copy_path import run as driver
from bench.scale.kestrel.dated.report import require

ORDER = (None, "0", "0", None)
DRIVER = "b5b84fc6113d578ce0505f65af0c04b50b1fdee9b9cd36e7ba1a690b7040070e"


def identity(stock, hook, client):
    return {f: digest(stock / f) for f in (*HOST, "Http11.dll")} | {
        "hook": digest(hook), "client": digest(client),
        "driver": sha256(inspect.getsource(driver.run).encode()).hexdigest(),
    }


def measured(read, client, pid, warm):
    stamps = []

    @contextmanager
    def inside():
        stamps.append(read())
        yield
        stamps.append(read())

    # The pinned trace=False path opens its no-op scope after ready,
    # around exactly the two process clocks, go and the final reply.
    # No driver subprocess or server code is patched.
    with patch.object(driver, "nullcontext", inside):
        result = driver.run(client, PORT, pid, False, workload=(SIZE, OPEN, warm, COUNT))
    go, done = stamps
    return dict(go=go, done=done, **result)


def trial(command, env, hook, folder, client):
    env.update(DOTNET_STARTUP_HOOKS=str(hook), WIRELAB_JIT_PIPES=str(folder))
    for name in ("in", "out"):
        os.mkfifo(folder / name)
    with open(folder / "in", "r+b", buffering=0) as writer, \
            open(folder / "out", "r+b", buffering=0) as reader, \
            server(command, PORT, env=env) as proc:
        start = monotonic_ns()
        clock = process_clock(proc.pid)

        def read(force=False):
            return sample(writer, reader, start, force)

        store(PORT, bytes(range(256)) * (SIZE // 256))
        read()
        startup = clock()
        windows = []
        for index, warm in enumerate(WINDOWS * 2):
            if index == 2:
                sleep(1)
            first = read()
            result = measured(read, client, proc.pid, warm)
            last = read()
            windows.append(dict(warm=warm, lifetime_ns=clock(), first=first, last=last, **result))
        control = read(True)
        require(proc.poll() is None, "server exit")
    return dict(startup_ns=startup, windows=windows, control=control)


def tiers(command, env, folder, client):
    output = folder / "summary"
    env.update(DOTNET_JitDisasmSummary="1", DOTNET_JitStdOutFile=str(output))
    with server(command, PORT, env=env) as proc:
        store(PORT, bytes(range(256)) * (SIZE // 256))
        result = driver.run(client, PORT, proc.pid, False, workload=(SIZE, OPEN, WINDOWS[0], COUNT))
        require(proc.poll() is None, "server exit")
    lines = output.read_text().splitlines()
    focus = [line for line in lines if "JIT compiled Wire:Session(" in line or
             "JIT compiled SocketWatch:Watch(" in line]
    return dict(summary=digest(output), focus=focus, workload=result)


def capture(stock, hook, client, probe=False):
    ids = identity(stock, hook, client)
    require(__debug__ and ids["client"] == CLIENT and ids["driver"] == DRIVER, "driver or assertions")
    require(not any(k.lower().startswith(("dotnet_tier", "complus_tier", "dotnet_system_net_sockets",
                                         "dotnet_jit", "complus_jit", "dotnet_startup_hooks"))
                    for k in os.environ), "unexpected overrides")
    GROUPS["HTTP watch"] = "watch"
    GROUPS["JIT probe"] = "probe"
    command = ["dotnet", str(stock / "Store.dll"), str(PORT), str(OPEN + SPARE)]
    for index, setting in enumerate(ORDER[:2] if probe else ORDER):
        env = dict(os.environ)
        if setting is not None:
            env["DOTNET_TieredPGO"] = setting
        with tempfile.TemporaryDirectory() as tmp:
            if probe:
                result = tiers(command, env, Path(tmp), client)
            else:
                result = trial(command, env, hook, Path(tmp), client)
        require(identity(stock, hook, client) == ids, "binary changed")
        print(json.dumps(dict(index=index, ids=ids, pgo=setting, **result), separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stock", "hook", "client"):
        parser.add_argument(name, type=lambda s: Path(s).resolve())
    parser.add_argument("--probe", action="store_true")
    capture(**vars(parser.parse_args()))
