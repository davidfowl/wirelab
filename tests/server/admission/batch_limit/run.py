"""Compare .NET 11 retirement budgets with identical #207 probes on Linux."""
import argparse
import json
import multiprocessing
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time
from unittest.mock import patch

from tests.interop import server
from tests.library import busy_progress as progress, busy_timeline, idle_slots
from tests.server.admission import busy_probe
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.driver_retirement import report as retirement, run as paired
from tests.server.admission.drivers import event_loop, run as drivers
from tests.server.admission.metrics import monitor
from tests.server.admission.receipt_order import run as receipt

ARMS = ("stock", "single")
BUDGET = "int budget = Math.Clamp(eligible / 8, 1, MaxBatch);"


def schedule(kind):
    if kind == "busy":
        yield from paired.schedule()
    else:
        for block in range(1, 5):
            for count in ((1, 16) if block % 2 else (16, 1)):
                yield f"{block}-idle-{count}", count, None


def arms(name):
    # Reverse each pair in alternate blocks, independently of driver order.
    return ARMS if int(name.split("-")[0]) % 2 else ARMS[::-1]


def build(work):
    hook = monitor.build(work)
    stock = busy_probe.build(work)
    single = shutil.copytree(stock.parent, work / "single") / stock.name
    # Rebuild just the library from the same absolute paths. Keep the
    # cursor, 32 probes, idle floor and all logging identical.
    src = work / "src/csharp"
    busy_probe.instrument(src / "IdleSlots.cs", [(BUDGET, "int budget = 1;")])
    subprocess.run(["dotnet", "build", "-c", "Release", "--disable-build-servers",
                    "-p:AllowUnsafeBlocks=false", "-v:q"], cwd=src / "Http11",
                   check=True, timeout=300)
    lib = src / "Http11/bin/Release/net11.0/Http11.dll"
    if digest(lib) == digest(stock.with_name(lib.name)):
        raise ValueError("candidate build did not change the library")
    shutil.copy(lib, single.with_name(lib.name))
    return dict(stock=stock, single=single), hook


def hashes(app, hook):
    files = [app, app.with_name("Http11.dll"), hook, Path(idle_slots.__file__), Path(event_loop.__file__)]
    return {f.name: digest(f) for f in files}


def silent(folder, app, hook, cpu, count):
    from . import idle
    folder.mkdir()
    port = progress.PORT
    cmd = ["taskset", "-c", str(cpu), "dotnet", app, str(port), str(progress.SLOTS)]
    env = monitor.environment(hook, folder)
    env["HTTP11_BUSY_CASE"] = "busy"
    with (folder / "server.log").open("x") as log, server(cmd, port, env=env, stderr=log) as proc:
        if os.sched_getaffinity(proc.pid) != {cpu}:
            raise ValueError("unexpected server placement")
        with monitor.measure(proc.pid, folder) as counters:
            before = time.process_time_ns()
            trace = idle.measure(port, count)
            elapsed = time.process_time_ns() - before
    trace.update(server=counters, client_cpu_ns=elapsed)
    (folder / "clients.json").write_text(json.dumps(trace))


def launch(folder, app, hook, client, cpu, case, driver):
    os.sched_setaffinity(0, {client})
    if driver:
        with patch.object(receipt, "measure", return_value=drivers.measure(driver)):
            with paired.finish_logging(folder, 1):
                receipt.busy(folder, app, hook, cpu, case == "pipelined")
    else:
        silent(folder, app, hook, cpu, case)
    # Fresh client process per launch. VmHWM includes startup and logging.
    line = next(s for s in Path("/proc/self/status").read_text().splitlines() if s.startswith("VmHWM:"))
    (folder / "client.peak").write_text(line.split()[1])


def capture(root, kind, client, cpu):
    if root.resolve().is_relative_to(busy_probe.ROOT):
        raise ValueError("keep raw observations outside the repository")
    if client == cpu or not {client, cpu} <= os.sched_getaffinity(0):
        raise ValueError("select distinct available CPUs")
    if time.get_clock_info("monotonic").implementation != "clock_gettime(CLOCK_MONOTONIC)":
        raise RuntimeError("expected Linux monotonic clock")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        apps, hook = build(Path(tmp))
        identities = {arm: hashes(app, hook) for arm, app in apps.items()}
        for arm in ARMS:
            (root / arm).mkdir()
            info = dict(client=client, other=cpu, python=platform.python_version(), builds=identities[arm])
            if kind == "busy":
                info["drain_ms"] = 1000
            (root / arm / "builds.json").write_text(json.dumps(info))
        context = multiprocessing.get_context("spawn")
        for name, case, driver in schedule(kind):
            for arm in arms(name):
                print(kind, name, arm, flush=True)
                app = apps[arm]
                proc = context.Process(target=launch,
                                       args=(root / arm / name, app, hook, client, cpu, case, driver))
                proc.start()
                proc.join()
                if proc.exitcode or hashes(app, hook) != identities[arm]:
                    raise RuntimeError(f"failed launch or changed inputs in {arm}/{name}")


def extract(root, kind):
    results = {}
    for arm in ARMS:
        path = root / arm
        if kind == "busy":
            data = retirement.extract(path)
        else:
            from . import idle
            rows = []
            for name, count, _ in schedule(kind):
                trace = json.loads((path / name / "clients.json").read_text())
                events = list(busy_timeline.events(path / name / "server.log"))
                row = idle.extract(trace, events)
                row.update(name=name, server=trace["server"], client_cpu_ns=trace["client_cpu_ns"])
                rows.append(row)
            data = dict(settings=json.loads((path / "builds.json").read_text()), launches=rows)
        for row in data["launches"]:
            row["client_peak_kib"] = int((path / row["name"] / "client.peak").read_text())
        results[arm] = data
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("busy", "idle"))
    parser.add_argument("--keep", required=True, type=Path)
    parser.add_argument("--cpus", required=True, nargs=2, type=int)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable response assertions")
    capture(args.keep, args.kind, *args.cpus)
    with (args.keep / "results.json").open("x") as out:
        print(json.dumps(extract(args.keep, args.kind), separators=(",", ":")), file=out)
