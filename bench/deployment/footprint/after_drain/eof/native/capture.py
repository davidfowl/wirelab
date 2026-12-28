"""Separate real close CPU from steady GETs and the final reuse sweep."""
from functools import partial
from itertools import permutations
import json
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch

from ..capture import exchange
from ....budget26.factors import run
from ....budget26.factors.run import PEERS, WAVES, base, pace, require, retained
from ....budget26.paced.inputs import HOSTS, STORE, compiler_input

ARMS = ("stock", "skip", "repeat")
LIBRARIES = {
    "stock/Http11.dll": "af06b53401f867c9a19ae50ebbb1ca1d318bff86eccc27b9e93d3f2c385bcb62",
    "skip/Http11.dll": "5a667a99a74b26092b6e8cfe92f7500c0edc327a5e0c92a2e025db50013c966c",
}


def validate(pins, probe=False, *, builds=ARMS[:2]):
    files = {run.key(a, probe) for a in builds}
    libraries = {f"{a}/Http11.dll": LIBRARIES[f"{a}/Http11.dll"] for a in builds}
    require(pins.keys() == libraries.keys() | files | {"client"}
            and len(set(pins.values())) == len(pins)
            and all(re.fullmatch("[0-9a-f]{64}", v) for v in pins.values())
            and libraries.items() <= pins.items(), "build inputs")


def artifacts(root, probe=False, *, builds=ARMS[:2]):
    kind = "probe" if probe else "ordinary"
    pins = {"client": base.digest(root / "client")}
    for arm in builds:
        folder = root / f"{arm}-{kind}"
        tree = folder / "tree"
        project = tree / STORE
        pins[arm + "/Http11.dll"] = base.digest(compiler_input(tree))
        require(base.digest(project / "obj/Release/net11.0/linux-x64/Store.dll") ==
                HOSTS[f"stock-{kind}"], "changed store")
        binary = base.digest(folder / "app/Store")
        require(binary == base.digest(project / "bin/Release/net11.0/linux-x64/native/Store"),
                "native copy")
        pins[run.key(arm, probe)] = binary
    validate(pins, probe, builds=builds)
    return pins


def jobs(mode, *, arms=ARMS):
    if mode == "probe":
        for batch, order in enumerate((arms[:2], arms[:2][::-1]), 1):
            for lanes in ((4, PEERS) if batch == 1 else (PEERS, 4)):
                for arm in order:
                    yield batch, arm, lanes
        return
    require(mode == "confirm", "unknown schedule")
    for batch, order in enumerate(permutations(arms), 1):
        for lanes in ((4, PEERS) if batch % 2 else (PEERS, 4)):
            for arm in order:
                yield batch, arm, lanes


def cycle(root, proc, ids, sample, lanes, last, probe, *, waves=WAVES):
    # Same cadence as first_fill/paced/retained. Hold all connections
    # after the last checked response to time release separately.
    require(not last, "unexpected collection")
    command = pace.command(["env", f"WIRELAB_SENDERS={lanes}", root / "client",
                            str(base.PORT), str(PEERS), str(waves), "4"])
    with base.run.child(command) as driver:
        require(base.run.line(driver) == "ready", "warmup")
        pace.check_affinity(ids, driver.pid, root / "client")
        result = dict(warm=sample())
        server, client = base.process_clock(proc.pid), base.process_clock(driver.pid)
        driver_start, start = client(), server()
        driver.stdin.write("go\n")
        driver.stdin.flush()
        require(base.run.line(driver) == "done", "timed replies")
        result.update(cpu_ns=server() - start, client_cpu_ns=client() - driver_start)
        result["end"] = sample()
        trace = json.loads(driver.stdout.readline())
        driver.stdin.write("reuse\n")
        driver.stdin.flush()
        require(base.run.line(driver) == "reused", "final GETs")
        pace.check_affinity(ids, driver.pid, root / "client")
        result["final_checked"] = base.connected(ids)
        if probe:
            result["before_close"] = base.run.counters(proc, "sample")
        then, before = time.monotonic_ns(), server()
        driver.stdin.close()
        require(driver.wait(timeout=25) == 0, "client close")
        result["drained"] = sample(empty=True)
        result.update(close_cpu_ns=server() - before, close_wall_ns=time.monotonic_ns() - then)
        require(proc.poll() is None and base.identity(proc.pid) == ids, "process identity")
    for wave in trace["waves"]:
        require(all(a[2] <= b[0] for a, b in zip(wave, wave[lanes:])), "overlapping sender")
    result.update(base.active.summarize(trace, PEERS, waves))
    result.update(pace.clocks.summarize(trace, PEERS, waves))
    with patch.object(pace.clocks, "WAVES", waves):
        pace.clocks.check(result)
    return result


def check(root, *, builds=ARMS[:2]):
    pins = artifacts(root, builds=builds)
    for arm in builds:
        binary = root / f"{arm}-ordinary/app/Store"
        with base.port_lock(base.PORT), base.run.child([binary, str(base.PORT), "16"]) as proc:
            base.run.ready(proc)
            ids = base.identity(proc.pid)
            base.store(base.PORT, run.PAYLOAD)
            for _ in range(16):
                for first in (True, False):
                    exchange(first, arm)
            retained.drained(ids)
            require(proc.poll() is None and base.identity(proc.pid) == ids, "listener identity")
        print(arm, "64 GETs, reuse and both FIN orders", flush=True)
    require(pins == artifacts(root, builds=builds), "changed binaries")


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve()
    require(__debug__, "enable checks")
    mode = sys.argv[2] if len(sys.argv) == 3 else "confirm"
    require(mode in ("probe", "confirm"), "select probe or confirm")
    if mode == "confirm":
        check(root)
    builds = partial(artifacts, probe=mode == "probe")
    with (patch.object(run, "jobs", jobs), patch.object(run, "artifacts", builds),
          patch.object(retained, "cycle", cycle)):
        run.capture(root, mode)
