"""Hold the same process across three generations of 1,000 persistent sockets."""
from collections import Counter
import json
import os
from pathlib import Path
import sys
import time

from .. import run as paced
from ...run import baseline, artifacts

PEERS, WAVES = baseline.PEERS, baseline.WAVES
CYCLES = 3
QUIET = 2
ARMS = ("stock", "inline", "nginx", "stock-probe", "inline-probe")


def schedule():
    for batch, widths, arms in ((1, (4, PEERS), ARMS), (2, (PEERS, 4), ARMS[::-1])):
        for width in widths:
            for arm in arms:
                yield batch, width, arm


def key(arm):
    if arm == "nginx":
        return arm
    return arm.split("-")[0] + ("/Probe" if arm.endswith("-probe") else "/Store")


def drained(ids):
    deadline = time.monotonic() + 5
    while True:
        counts = Counter()
        for pid in ids:
            counts.update(baseline.run.sample(pid, baseline.PORT))
        if counts == dict(listening=len(ids), established=0, other=0, duplicates=0):
            return 0
        if time.monotonic() >= deadline:
            raise ValueError(f"waiting for drain: {counts}")
        time.sleep(.02)


def cycle(root, proc, ids, sample, lanes, last, probe):
    command = paced.command(["env", f"WIRELAB_SENDERS={lanes}", root / "client",
                             str(baseline.PORT), str(PEERS), str(WAVES), "4"])
    with baseline.run.child(command) as driver:
        if baseline.run.line(driver) != "ready":
            raise RuntimeError("warmup")
        paced.check_affinity(ids, driver.pid, root / "client")
        result = dict(warm=sample())
        server = [baseline.process_clock(pid) for pid in ids]
        client = baseline.process_clock(driver.pid)
        driver_start = client()
        start = sum(clock() for clock in server)
        driver.stdin.write("go\n")
        driver.stdin.flush()
        if baseline.run.line(driver) != "done":
            raise RuntimeError("missing measured replies")
        result.update(cpu_ns=sum(clock() for clock in server) - start,
                      client_cpu_ns=client() - driver_start)
        result["end"] = sample()
        if last:
            then = time.monotonic_ns()
            time.sleep(QUIET)
            result["quiet_ns"] = time.monotonic_ns() - then
            result["quiet"] = sample()
            if probe:
                result["collected"] = sample(collect=True)
        paced.check_affinity(ids, driver.pid, root / "client")
        trace = json.loads(driver.stdout.readline())
        # EOF authorizes one last verified GET on every original socket.
        driver.stdin.close()
        if driver.wait(timeout=25) or proc.poll() is not None or baseline.identity(proc.pid) != ids:
            raise RuntimeError("final GET or process identity")
        result["final_checked"] = PEERS
    result["drained"] = sample(empty=True)
    for wave in trace["waves"]:
        if any(a[2] > b[0] for a, b in zip(wave, wave[lanes:])):
            raise ValueError("overlap within sender")
    result.update(baseline.active.summarize(trace, PEERS, WAVES))
    result.update(paced.clocks.summarize(trace, PEERS, WAVES))
    paced.clocks.check(result)
    return result


def measure(root, arm, lanes, row):
    probe = arm.endswith("-probe")
    label = "nginx" if arm == "nginx" else "stock"
    folder = root if label == "nginx" else root / arm.split("-")[0]
    with baseline.host(folder, label, probe) as (proc, config):
        ids = baseline.identity(proc.pid)
        if len(ids) != (5 if arm == "nginx" else 1):
            raise ValueError("process count")
        row.update(binary=baseline.digest(Path(f"/proc/{proc.pid}/exe")), processes=len(ids))
        if probe:
            row["config"] = config

        def sample(*, empty=False, collect=False):
            peers = drained(ids) if empty else baseline.connected(ids)
            point = dict(peers=peers, pss=baseline.pss(ids))
            if probe:
                point["gc"] = baseline.run.counters(proc, "collect" if collect else "sample")
                if collect:
                    point["peers"] = baseline.connected(ids)
                    point["pss"] = baseline.pss(ids)
            return point

        row["idle"] = sample(empty=True)
        baseline.store(baseline.PORT, bytes(range(3)))
        for n in range(CYCLES):
            row["cycles"].append(cycle(root, proc, ids, sample, lanes, n == CYCLES - 1, probe))


def capture(root, output):
    if not __debug__ or os.sched_getaffinity(0) != paced.SERVER:
        raise ValueError("expected CPUs 0-3 and assertions")
    if os.getenv("DOTNET_PROCESSOR_COUNT") != "4" or any(
            k.upper().startswith(("DOTNET_GC", "COMPLUS_GC")) for k in os.environ):
        raise ValueError("expected four processors, no GC overrides")
    pins = artifacts(root, nginx=True)
    with output.open("x") as out:
        print(json.dumps(pins), file=out, flush=True)
        for batch, lanes, arm in schedule():
            print(batch, lanes, arm, flush=True)
            row = dict(batch=batch, senders=lanes, server=arm, cycles=[])
            try:
                measure(root, arm, lanes, row)
                if row["binary"] != pins[key(arm)]:
                    raise ValueError("wrong executable")
            except Exception as error:
                print(json.dumps(dict(row, failed=type(error).__name__)), file=out, flush=True)
                raise
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)
    if artifacts(root, nginx=True) != pins:
        raise RuntimeError("binary changed")


if __name__ == "__main__":
    capture(Path(sys.argv[1]).resolve(), Path(sys.argv[2]))
