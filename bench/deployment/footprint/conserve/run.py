"""Two sender counts over the same 1,000 persistent sockets, one process at a time."""
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from itertools import permutations
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from bench.library import process_clock
from bench.scale.active import run as active
from bench.scale.run import command, store
from comparison.boundary.run import nginx_command
from tests.interop import port_lock, server
from .. import run, memory

PEERS, WAVES = 1000, 96
AOT = ("stock", "conserve", "repeat")
OPTION = "DOTNET_GCConserveMemory"
PORT = run.PORT


def schedule(probe):
    if probe:
        for n, pair in enumerate((AOT[:2], AOT[:2][::-1]), 1):
            for lanes in (4, PEERS):
                for arm in pair:
                    yield n, lanes, arm
        return
    for n, order in enumerate(permutations(AOT), 1):
        refs = ("Go", "nginx") if n % 2 else ("nginx", "Go")
        for lanes in ((4, PEERS) if n % 2 else (PEERS, 4)):
            for arm in (refs[0], *order, refs[1]):
                yield n, lanes, arm


def digest(file):
    return sha256(file.read_bytes()).hexdigest()


def identity(pid):
    return {p: Path(f"/proc/{p}/stat").read_text().rsplit(")", 1)[1].split()[19]
            for p in active.processes(pid)}


def pss(pids):
    fields = Counter()
    for p in pids:
        data = Path(f"/proc/{p}/smaps_rollup").read_text()
        for line in data.splitlines():
            if line.startswith(("Pss:", "Pss_Anon:", "Pss_File:", "Pss_Shmem:")):
                key, amount, unit = line.split()
                if unit != "kB":
                    raise ValueError("PSS unit")
                fields[key[:-1]] += int(amount)
    return fields


def connected(pids):
    total = Counter()
    for p in pids:
        total.update(run.sample(p, PORT))
    # nginx shares one listening socket. Established sockets belong
    # to an individual worker and must sum to exactly the client count.
    if total["established"] != PEERS or total["other"] or total["duplicates"]:
        raise ValueError(f"unexpected TCP counts {total}")
    return total["established"]


@contextmanager
def host(root, arm, probe):
    with TemporaryDirectory() as name:
        temp = Path(name)
        if arm == "nginx":
            cmd = command("nginx x4", nginx_command(root / "nginx", temp, PORT), temp, PEERS)
        elif arm == "Go":
            cmd = [root / "origin", str(PORT)]
        else:
            cmd = [root / ("Probe" if probe else "Store"), str(PORT), str(PEERS + 24)]
        env = os.environ.copy()
        if arm == "conserve":
            env[OPTION] = "9"
        if probe:
            with port_lock(PORT), run.child(["env", *([OPTION + "=9"] if arm == "conserve" else []), *cmd]) as proc:
                run.ready(proc)
                config = {}
                for line in iter(proc.stdout.readline, "configured\n"):
                    key, value = line.split()
                    config[key] = value
                yield proc, config
        else:
            with server(cmd, PORT, env=env) as proc:
                time.sleep(.1)
                yield proc, None


def measure(root, arm, lanes, probe, *, pacing=None):
    with host(root, arm, probe) as (proc, config):
        ids = identity(proc.pid)
        if len(ids) != (5 if arm == "nginx" else 1):
            raise ValueError("process count")
        binary = digest(Path(f"/proc/{proc.pid}/exe"))
        clocks = [process_clock(p) for p in ids]
        idle = pss(ids)
        store(PORT, bytes(range(3)))
        cmd = ["env", f"WIRELAB_SENDERS={lanes}", root / "client", str(PORT), str(PEERS), str(WAVES), "4"]
        if pacing:
            cmd = pacing.command(cmd)
        with run.child(cmd) as client:
            if run.line(client) != "ready":
                raise ValueError("warmup")
            if pacing:
                pacing.check_affinity(ids, client.pid, root / "client")
            warm = pss(ids)
            before = connected(ids)
            if probe:
                first = run.counters(proc, "sample")
            driver = process_clock(client.pid)
            if pacing:
                shared = pacing.throttling()
            driver_start = driver()
            start = sum(c() for c in clocks)
            client.stdin.write("go\n")
            client.stdin.flush()
            if run.line(client) != "done":
                raise ValueError("missing completion")
            cpu = sum(c() for c in clocks) - start
            client_cpu = driver() - driver_start
            end = pss(ids)
            if pacing:
                delta = pacing.throttling()
                delta.subtract(shared)
                pacing.check_affinity(ids, client.pid, root / "client")
            after = connected(ids)
            result = {}
            if probe:
                result.update(config=config, first=first, last=run.counters(proc, "sample"))
            else:
                parts = Counter()
                for pid in ids:
                    parts.update(memory.split(*memory.snapshot(pid), None)["parts"])
                result["maps"] = parts
            trace = json.loads(client.stdout.readline())
            client.stdin.close()
            if client.wait(timeout=25) or proc.poll() is not None or identity(proc.pid) != ids:
                raise ValueError("final GET or process identity")
            for wave in trace["waves"]:
                if any(a[2] > b[0] for a, b in zip(wave, wave[lanes:])):
                    raise ValueError("overlapping requests in a lane")
            summary = active.summarize(trace, PEERS, WAVES)
            if pacing:
                summary.update(pacing.summarize(trace, PEERS, WAVES, delta))
            return dict(binary=binary, processes=len(ids), warm_peers=before, end_peers=after,
                        idle=idle, warm=warm, end=end, cpu_ns=cpu, client_cpu_ns=client_cpu, **summary, **result)


def capture(root, mode):
    if not __debug__ or mode not in ("trials", "probe") or len(os.sched_getaffinity(0)) != 4:
        raise ValueError("expected four CPUs and assertions")
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "4" or any(k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("expected four processors, no GC overrides")
    pins = {k: digest(root / k) for k in ("Store", "Probe", "nginx", "origin", "client")}
    probe = mode == "probe"
    with (root / f"{mode}.jsonl").open("x") as out:
        print(json.dumps(pins), file=out, flush=True)
        for batch, lanes, arm in schedule(probe):
            row = dict(batch=batch, senders=lanes, server=arm)
            print(batch, lanes, arm, flush=True)
            try:
                row.update(measure(root, arm, lanes, probe))
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=out, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
    if any(digest(root / k) != h for k, h in pins.items()):
        raise RuntimeError("binary changed")


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve(), sys.argv[2])
