"""Keep the §655 host and client intact. Bracket entire driver calls."""
import argparse
import json
import os
from pathlib import Path
import select
import tempfile
from time import monotonic_ns, sleep

from bench.csharp.early_tier.run import (
    CLIENT, COUNT, GROUPS, OPEN, ORDER, PORT, SIZE, SPARE, WINDOWS,
    digest, pins, process_clock, run, server, store,
)


def sample(command, response, start, force=False):
    before = monotonic_ns() - start
    command.write(b"+\n" if force else b"?\n")
    if not select.select([response], [], [], 10)[0]:
        raise TimeoutError("JitInfo snapshot")
    tag, methods, il, ticks, local = map(int, response.readline().split())
    if tag != 1 + force:
        raise ValueError("control mismatch")
    return dict(before=before, after=monotonic_ns() - start, methods=methods,
                il=il, ticks=ticks, local=local)


def trial(root, arm, client, hook, folder, *, single=False):
    env = dict(os.environ, DOTNET_STARTUP_HOOKS=str(hook), WIRELAB_JIT_PIPES=str(folder))
    if single:
        env["DOTNET_TieredCompilation"] = "0"
    cmd = ["dotnet", str(root / arm / "Store.dll"), str(PORT), str(OPEN + SPARE)]
    for name in ("in", "out"):
        os.mkfifo(folder / name)
    # Keep one end open here so both opens are bounded even if the hook fails.
    with open(folder / "in", "r+b", buffering=0) as command, \
            open(folder / "out", "r+b", buffering=0) as response, \
            server(cmd, PORT, env=env) as proc:
        clock = process_clock(proc.pid)
        start = monotonic_ns()
        store(PORT, bytes(range(256)) * (SIZE // 256))
        sample(command, response, start)  # prime output formatting
        startup = clock()
        readings = []
        for index, warm in enumerate(WINDOWS * 2):
            if index == len(WINDOWS):
                sleep(1)
            first = sample(command, response, start)
            result = run(client, PORT, proc.pid, False, workload=(SIZE, OPEN, warm, COUNT))
            last = sample(command, response, start)
            readings.append(dict(warm=warm, lifetime_ns=clock(), first=first, last=last, **result))
        control = sample(command, response, start, force=True)
        if proc.poll() is not None:
            raise ValueError("server exit")
    return dict(arm=arm, startup_ns=startup, windows=readings, control=control)


def capture(root, client, hook, single=False):
    if not __debug__ or digest(client) != CLIENT:
        raise ValueError("use the pinned driver with assertions enabled")
    if any(k.lower().startswith(("dotnet_tier", "complus_tier", "dotnet_system_net_sockets",
                                 "dotnet_jit", "complus_jit", "dotnet_startup_hooks")) for k in os.environ):
        raise ValueError("unset JIT, socket and hook overrides")
    GROUPS["HTTP watch"] = "watch"
    GROUPS["JIT probe"] = "probe"
    builds, observer = pins(root), digest(hook)
    for index, arm in enumerate(ORDER[:1] if single else ORDER):
        with tempfile.TemporaryDirectory() as tmp:
            row = trial(root, arm, client, hook, Path(tmp), single=single)
        if single:
            row["DOTNET_TieredCompilation"] = "0"
        if pins(root) != builds or digest(client) != CLIENT or digest(hook) != observer:
            raise ValueError("binary changed")
        print(json.dumps(dict(index=index, ids=builds, client=CLIENT, hook=observer, **row),
                         separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "client", "hook"):
        parser.add_argument(name, type=lambda value: Path(value).resolve())
    parser.add_argument("--single", action="store_true")
    capture(**vars(parser.parse_args()))
