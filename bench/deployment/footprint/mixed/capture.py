"""Measure stopped C# listeners. Keep the existing mixed-stops protocol and time limits."""
import argparse
from collections import Counter
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile

from tests.server.writer_pressure.mixed import stop
from ..ledger.capture import observe
from ..ledger.maps import snapshot
from ..memory import split
from ..run import inspect

ORDER = ((True, True), (False, True), (False, False), (True, False))


def sample(proc, pipes, action):
    counters = observe(*pipes, action) if pipes else None
    pss = stop.memory(proc.pid, "smaps_rollup", "Pss")
    ranges, pages, _ = snapshot(proc.pid)
    parts = Counter()
    for kind, amount in pages:
        parts[kind] += amount
    return dict(pss=pss, parts=parts, counters=counters), ranges, pages


def identity(root):
    binary = root / "app/Mixed.dll"
    builds = stop.identity("C#", binary)
    for path in (binary.with_suffix(".runtimeconfig.json"), root / "reader/Reader.dll",
                 root / "hook/NativeHook.dll"):
        builds[path.name] = sha256(path.read_bytes()).hexdigest()
    return builds


def measure(root, cache, probe):
    binary = root / "app/Mixed.dll"
    builds = identity(root)
    port = stop.host.free_port()
    cmd = ["dotnet", binary, "--mixed-stop", str(port), str(stop.GRACE_MS), str(stop.CYCLES + 1)]
    env = dict(os.environ, DOTNET_PROCESSOR_COUNT="4")
    if not cache:
        env["DOTNET_JitHostMaxSlabCache"] = "0"

    rows, samples = [], []
    with stop.port_lock(port), tempfile.TemporaryDirectory(dir=root) as tmp, ExitStack() as stack:
        pipes = []
        if probe:
            env.update(DOTNET_STARTUP_HOOKS=str(root / "hook/NativeHook.dll"), WIRELAB_MEMORY_PIPES=tmp)
            for name in ("in", "out"):
                path = Path(tmp) / name
                os.mkfifo(path)
                pipes.append(stack.enter_context(path.open("r+b", buffering=0)))
        proc = stack.enter_context(subprocess.Popen(cmd, env=env, stdin=subprocess.PIPE,
                                                   stdout=subprocess.PIPE, bufsize=0))
        stack.callback(proc.kill)
        for index in range(stop.CYCLES):
            rows.append(stop.generation(proc, port, index, False, False))
            samples.append(sample(proc, pipes, "sample")[0])

        # Intervene only after the last natural measurement. A separate
        # reader process would change the PSS of shared runtime images.
        heap = None
        if probe:
            for action in ("collect", "trim"):
                reading, ranges, pages = sample(proc, pipes, action)
                samples.append(reading)
            heap = split(ranges, pages, inspect(root, proc, ranges))
            # Linux createdump inherits the target's stdout. The helper
            # has exited and the listener still waits for "restart". Read
            # only its diagnostics, never include dump paths in the trace.
            while select.select([proc.stdout], [], [], 0)[0]:
                if not proc.stdout.readline().startswith(b"[createdump] "):
                    raise ValueError("unexpected host output during dump")

        rows.append(stop.generation(proc, port, stop.CYCLES, True, False))
        stop.equal(proc.wait(stop.TIMEOUT), 0, "host exit")
        stop.equal(proc.stdout.read(), b"", "extra reports")
    stop.equal(identity(root), builds, "unchanged builds")
    stop.judge_mixed_stop([dict(row, builds=builds) for row in rows])
    return dict(cache=cache, probe=probe, builds=builds, rows=rows, samples=samples, heap=heap)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="private build directory")
    args = parser.parse_args()
    if any(k.lower().startswith(("complus_", "dotnet_gc", "dotnet_jit", "dotnet_tiered", "dotnet_startup_hooks",
                                 "malloc_", "glibc_tunables", "ld_preload")) for k in os.environ):
        raise ValueError("remove runtime and allocator overrides")
    os.umask(0o077)
    for cache, probe in ORDER + ORDER[::-1]:
        print(json.dumps(measure(args.root.resolve(), cache, probe), separators=(",", ":")), flush=True)
