"""Measure the two private builds with the original threaded driver (#161)."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import tempfile
from unittest.mock import patch

from tests.library import busy_progress as progress, idle_slots
from tests.server.admission.busy_gap.report import trial
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.drivers import run as drivers
from tests.server.admission.metrics import monitor
from . import admission, variant


def pairs():
    for case, count in (("ordinary", 6), ("active", 2)):
        for i in range(1, count + 1):
            for floor in ((100, 300) if i % 2 else (300, 100)):
                yield f"{case}-{i}-{floor}", case, floor


def capture(root, client, server):
    original = os.sched_getaffinity(0)
    if client == server or not {client, server} <= original:
        raise ValueError("choose distinct client and server CPUs from the affinity mask")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        hook = monitor.build(Path(tmp))
        apps = {f: variant.build(Path(tmp) / str(f), f == 300) for f in (100, 300)}
        shutil.copyfile(apps[100], apps[300])

        def hashes(floor):
            app = apps[floor]
            return {p.name: digest(p) for p in (app, app.with_name("Http11.dll"), hook)}

        builds = {str(f): hashes(f) for f in apps}
        if builds["100"]["Http11.dll"] == builds["300"]["Http11.dll"]:
            raise ValueError("missing variant")
        settings = dict(client=client, other=server, python=platform.python_version(), builds=builds)
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            for name, case, floor in pairs():
                print("Capturing", name, flush=True)
                folder = root / name
                command = ["dotnet", str(apps[floor])]
                with patch.object(progress, "COMMAND", command):
                    progress.workload(folder, split=progress.CASES[case][0], hook=hook,
                                      server_cpu=server, driver=drivers.measure("threads"))
                trace = json.loads((folder / "clients.json").read_text())
                (folder / "client.cpu").write_text(str(trace["client_cpu_ns"]) + "\n")
                idle = admission.measure(["taskset", "-c", str(server), *command])
                build = hashes(floor)
                if build != builds[str(floor)]:
                    raise RuntimeError("build changed during measurement")
                (folder / "run.json").write_text(json.dumps(dict(build=build, idle=idle)) + "\n")
        finally:
            os.sched_setaffinity(0, original)


def replay(root):
    settings = json.loads((root / "builds.json").read_text())
    if settings["client"] == settings["other"]:
        raise ValueError("expected separate CPUs")
    missed = []
    for name, case, floor in pairs():
        folder = root / name
        metadata = json.loads((folder / "run.json").read_text())
        if metadata["build"] != settings["builds"][str(floor)]:
            raise ValueError("wrong library or harness")
        trace = json.loads((folder / "clients.json").read_text())
        if trace["driver"] != idle_slots.__name__:
            raise ValueError("wrong driver")
        result = trial(folder, settings, "apart", case)
        if result["client_cpu_ns"] != trace["client_cpu_ns"]:
            raise ValueError("client CPU mismatch")
        if result["waiter_error"] is not None:
            # trial returns early on a waiter error. Retain counters anyway.
            progress.check_window(trace)
            result["server"] = trace["metrics"]
        result.update(drivers.timing(trace), throttles=trace["throttles"])
        print(json.dumps(dict(name=name, library=metadata["build"]["Http11.dll"],
                              idle=metadata["idle"], **result)), flush=True)
        if (result["failed"] or result["waiter_error"] is not None or metadata["idle"]["errors"]
                or "exception" in result or "inconclusive" in result):
            missed.append(name)
    if missed:
        raise SystemExit("Failures or incomplete observations retained in " + ", ".join(missed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--cpus", type=int, nargs=2, metavar=("CLIENT", "SERVER"))
    args = parser.parse_args()
    if not __debug__ or bool(args.keep) != bool(args.cpus):
        parser.error("enable assertions and specify --cpus only with --keep")
    if args.keep:
        capture(args.keep, *args.cpus)
    else:
        replay(args.replay)
