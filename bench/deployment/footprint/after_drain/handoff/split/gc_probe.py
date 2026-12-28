"""Measure GC history on separate instrumented processes. Force only after drain."""
import json
import os
import re
from pathlib import Path
import sys
import time

from . import capture, report
from ...native.natural.report import counters
from .... import run
from ....report import require


def order():
    cases = [(engine, arm) for engine in capture.ENGINES for arm in ("stock", "scoped")]
    for batch, items in enumerate((cases, reversed(cases)), 1):
        for case in items:
            yield batch, *case


def sample(proc, peers, command="sample"):
    until = time.monotonic() + 2
    before = run.sample(proc.pid, run.PORT)
    while before != dict(listening=1, established=peers, other=0, duplicates=0) and time.monotonic() < until:
        time.sleep(.01)
        before = run.sample(proc.pid, run.PORT)
    run.check(before, peers)
    gc = run.counters(proc, command)
    pss = run.memory(proc.pid, "smaps_rollup", "Pss")
    after = run.sample(proc.pid, run.PORT)
    run.check(after, peers)
    return dict(command=command, gc=gc, pss=pss, before=before, after=after)


def trial(probes, driver, batch, engine, arm):
    binary = probes / arm
    host = ["dotnet", binary / "jit/Store.dll"] if engine == "jit" else [binary / "Store"]
    load = ["taskset", "-c", "4", "env", "GOMAXPROCS=1", driver, str(run.PORT), "/stored-body",
            "3", "4", "4", str(capture.WARM), str(capture.MEASURED)]
    with run.port_lock(run.PORT), run.child([*host, str(run.PORT), "1024"]) as server:
        run.ready(server)
        ready = sample(server, 0)
        run.store(run.PORT, bytes(range(3)))
        with run.child(load) as client:
            require(run.line(client) == "ready", "warmup")
            warm = sample(server, 4)
            data = capture.window(server, client, driver)
            active = sample(server, 4)
            client.stdin.write("x")
            client.stdin.close()
            require(client.wait(timeout=10) == 0, "client exit")
        capture.wait(server, 1)
        start = time.monotonic_ns()
        time.sleep(.25)
        quiet = time.monotonic_ns() - start
        drained = sample(server, 0)
        forced = sample(server, 0, "collect")
    return dict(batch=batch, engine=engine, arm=arm, warmup=capture.WARM,
                checked=data["checked"], redials=data["redials"], quiet_ns=quiet,
                ready=ready, warm=warm, active=active, drained=drained, forced=forced)


def identities(root, probes):
    # The Go build embeds source paths. Always use the actual ordinary-run driver.
    return capture.pins(probes) | {"close/load": capture.pins(root)["close/load"]}


def check_pins(pins, reference):
    require(set(pins) == set(reference), "files")
    for path in pins:
        same = path.endswith(("Http11.dll", "runtimeconfig.json", "/load"))
        require((pins[path] == reference[path]) == same, "counter host mismatch")


def collect(root, probes):
    require(__debug__ and os.getenv("DOTNET_PROCESSOR_COUNT") == "4" and
            os.sched_getaffinity(0) == capture.affinity.SERVER, "four server CPUs and assertions")
    require(not any(k.upper().startswith(("COMPLUS_GC", "DOTNET_GC")) for k in os.environ), "GC settings")
    reference, _ = report.read(root)
    pins = identities(root, probes)
    check_pins(pins, reference["builds"])
    with (root / "gc.jsonl").open("x") as out:
        print(json.dumps(pins), file=out, flush=True)
        for case in order():
            print(*case, flush=True)
            result = trial(probes, root / "close/load", *case)
            print(json.dumps(result, separators=(",", ":")), file=out, flush=True)
    require(pins == identities(root, probes), "changed probes")


PHASES = ("ready", "warm", "active", "drained", "forced")


def validate(pins, rows, reference):
    check_pins(pins, reference)
    require(all(re.fullmatch("[0-9a-f]{64}", digest) for digest in pins.values())
            and pins["stock/jit/Store.dll"] == pins["scoped/jit/Store.dll"]
            and pins["stock/Store"] != pins["scoped/Store"], "counter builds")
    for row, case in zip(rows, order(), strict=True):
        require((row["batch"], row["engine"], row["arm"]) == case, "probe order")
        require((row["warmup"], row["checked"], row["redials"]) ==
                (capture.WARM, capture.MEASURED, capture.MEASURED)
                and row["quiet_ns"] >= 250_000_000, "probe workload")
        previous = None
        for phase in PHASES:
            point = row[phase]
            forced = phase == "forced"
            require(point["command"] == ("collect" if forced else "sample"), "unexpected GC command")
            peers = capture.PEERS if phase in ("warm", "active") else 0
            for key in ("before", "after"):
                run.check(point[key], peers)
            require(type(point["pss"]) is int and point["pss"] > 0, "probe memory")
            counters(point["gc"], previous, forced)
            previous = point["gc"]


def read(root):
    reference, _ = report.read(root)
    with (root / "gc.jsonl").open() as stream:
        pins = json.loads(next(stream))
        rows = list(map(json.loads, stream))
    validate(pins, rows, reference["builds"])
    return pins, rows


def replay(root):
    _, rows = read(root)
    print(*PHASES, "(MiB), drained and forced collections, bytes per measured GET")
    for row in rows:
        print(row["batch"], row["engine"], row["arm"])
        print("PSS", *(round(row[k]["pss"] / 1024, 2) for k in PHASES))
        for key in ("lastCommitted", "used"):
            print(key, *(round(row[k]["gc"][key] / 2**20, 2) for k in PHASES))
        delta = row["active"]["gc"]["allocated"] - row["warm"]["gc"]["allocated"]
        print(*(row[k]["gc"]["collections"] for k in ("drained", "forced")), round(delta / row["checked"], 2))


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:2] == ["--replay"] and len(sys.argv) in (2, 3):
        replay(Path(sys.argv[2]).resolve() if len(sys.argv) == 3 else report.HERE)
    elif len(sys.argv) == 3:
        collect(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
    else:
        sys.exit("expected ROOT PROBES or --replay [ROOT]")
