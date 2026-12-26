"""Compare two CPython switch intervals with the same native restore probe."""
import argparse
import json
import os
from pathlib import Path
import platform
import sys
import tempfile
from unittest.mock import patch

from tests.library import idle_slots
from tests.server.admission import busy_probe
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.metrics import monitor
from tests.server.admission.receipt_order import run as receipt
from tests.server.admission.resume_delay import native
from tests.server.admission.sleep_return.run import adapted


def schedule():
    for block in range(1, 5):
        cases = ("observed", "pipelined")
        intervals = (5000, 1000)
        for case in (cases if block % 2 else cases[::-1]):
            for us in (intervals if block in (1, 4) else intervals[::-1]):
                yield f"{block}-{case}-{us}", case, us


def launch(folder, app, hook, server, split, us):
    original = sys.getswitchinterval()
    values = dict(requested_us=us)
    try:
        sys.setswitchinterval(us / 1_000_000)
        values["before_us"] = round(sys.getswitchinterval() * 1_000_000)
        if values["before_us"] != us:
            raise ValueError("switch interval not applied")
        try:
            # receipt.busy starts the server under taskset and records both
            # affinities. The client interval covers every worker in this run.
            receipt.busy(folder, app, hook, server, split)
        finally:
            values["after_us"] = round(sys.getswitchinterval() * 1_000_000)
    finally:
        sys.setswitchinterval(original)
        restored = sys.getswitchinterval()
        values["restored_us"] = round(restored * 1_000_000)
        if folder.is_dir():
            (folder / "switch.json").write_text(json.dumps(values) + "\n")
        if restored != original:
            raise ValueError("switch interval not restored")
    if values["after_us"] != us:
        raise ValueError("switch interval changed during workload")


def capture(root, client, server):
    if root.resolve().is_relative_to(Path(__file__).resolve().parents[4]):
        raise ValueError("keep raw observations outside the checkout")
    original = os.sched_getaffinity(0)
    if client == server or not {client, server} <= original:
        raise ValueError("choose two available CPUs")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        app = busy_probe.build(work)
        hook = monitor.build(work)
        restore = native.build(work)
        driver = adapted(native.load(restore))
        files = [app, app.with_name("Http11.dll"), hook, restore, Path(idle_slots.__file__)]
        settings = dict(client=client, other=server, system=platform.platform(), python=platform.python_version(),
                        original_us=round(sys.getswitchinterval() * 1_000_000),
                        builds={p.name: digest(p) for p in files})
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            with patch.object(idle_slots, "busy", driver):
                for name, case, us in schedule():
                    print("Capturing", name, flush=True)
                    launch(root / name, app, hook, server, case == "pipelined", us)
        finally:
            os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=Path, required=True)
    parser.add_argument("--cpus", type=int, nargs=2, metavar=("CLIENT", "SERVER"), required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    capture(args.keep, *args.cpus)
