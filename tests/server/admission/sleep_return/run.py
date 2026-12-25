"""Observe the return from clock_nanosleep in the stamped busy-client driver."""
import argparse
import inspect
import json
import os
from pathlib import Path
import platform
import tempfile
from unittest.mock import patch

from tests.library import busy_progress as progress, idle_slots
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.metrics import monitor
from tests.server.admission.receive_stamps import run as stamped
from . import native


def schedule():
    for name, case, mode in stamped.schedule():
        arm = "python" if mode == "plain" else "native"
        yield name.rsplit("-", 1)[0] + "-" + arm, case, arm


def adapted(sleep):
    # Compile a private copy. Preserve the two existing Python timestamps,
    # and attach the native result after the second sample. The waiter's
    # 200 ms delay and the monitor's own sleeps must not be intercepted.
    source = inspect.getsource(idle_slots.busy)
    call = "time.sleep(BUSY_PAUSE_MS / 1000)"
    saved = 'row["sleep"].append([before, time.monotonic_ns()])'
    if source.count(call) != 1 or source.count(saved) != 1 or idle_slots.BUSY_PAUSE_MS != 30:
        raise ValueError("unexpected sleep site")
    indentation = next(line.split(saved)[0] for line in source.splitlines() if saved in line)
    source = source.replace(call, "sample = sleep()")
    source = source.replace(saved, saved + "\n" + indentation + 'row.setdefault("markers", []).append(sample)')
    # Resolve Client through idle_slots at invocation, after the stamped
    # driver has installed its reader. Keep all other module globals intact.
    namespace = dict(vars(idle_slots), sleep=sleep, Client=lambda port: idle_slots.Client(port))
    exec(compile(source, "<timed busy>", "exec"), namespace)
    return namespace["busy"]


def capture(root, client, server):
    original = os.sched_getaffinity(0)
    if client == server or not {client, server} <= original:
        raise ValueError("choose two available CPUs")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        hook = monitor.build(Path(tmp))
        helper = native.build(Path(tmp))
        annotated = adapted(native.load(helper))
        app = Path(progress.COMMAND[1])
        files = [app, app.with_name("Http11.dll"), hook, helper, Path(idle_slots.__file__)]
        settings = dict(client=client, other=server, system=platform.platform(), python=platform.python_version(),
                        builds={p.name: digest(p) for p in files})
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            for name, case, arm in schedule():
                print("Capturing", name, flush=True)
                folder = root / name
                with patch.object(idle_slots, "busy", annotated if arm == "native" else idle_slots.busy):
                    progress.workload(folder, split=progress.CASES[case][0], hook=hook,
                                      server_cpu=server, driver=stamped.measure("stamp"))
                trace = json.loads((folder / "clients.json").read_text())
                (folder / "client.cpu").write_text(str(trace["client_cpu_ns"]))
        finally:
            os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--cpus", type=int, nargs=2)
    args = parser.parse_args()
    if not __debug__ or bool(args.keep) != bool(args.cpus):
        parser.error("enable assertions and use --cpus CLIENT SERVER only with --keep")
    if args.keep:
        capture(args.keep, *args.cpus)
    from .report import replay
    replay(args.keep or args.replay)
