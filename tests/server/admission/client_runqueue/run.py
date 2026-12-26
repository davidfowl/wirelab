"""Pair the existing restore bracket with per-thread runnable wait observations."""
import argparse
import json
import os
from pathlib import Path
import platform
import tempfile
from unittest.mock import patch

from tests.library import idle_slots
from tests.server.admission import busy_probe
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.metrics import monitor
from tests.server.admission.receipt_order import run as receipt
from tests.server.admission.resume_delay import native as restore
from tests.server.admission.resume_delay.run import schedule as prior
from tests.server.admission.sleep_return.run import adapted
from . import native


def schedule():
    for name, case, old in prior():
        arm = "restore" if old == "wake" else "queue"
        yield name.rsplit("-", 1)[0] + "-" + arm, case, arm


def capture(root, client, server):
    original = os.sched_getaffinity(0)
    if client == server or not {client, server} <= original:
        raise ValueError("select two available CPUs")
    if root.resolve().is_relative_to(Path(__file__).resolve().parents[4]):
        raise ValueError("keep the raw capture outside the checkout")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        app = busy_probe.build(work)
        hook = monitor.build(work)
        plain, measured = restore.build(work), native.build(work)
        drivers = {"restore": adapted(restore.load(plain)), "queue": adapted(native.load(measured))}
        files = [app, app.with_name("Http11.dll"), hook, plain, measured, Path(idle_slots.__file__)]
        settings = dict(client=client, other=server, system=platform.system(), kernel=platform.release(),
                        python=platform.python_version(), builds={p.name: digest(p) for p in files})
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            for name, case, arm in schedule():
                print("Capturing", name, flush=True)
                with patch.object(idle_slots, "busy", drivers[arm]):
                    receipt.busy(root / name, app, hook, server, case == "pipelined")
        finally:
            os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=Path, required=True)
    parser.add_argument("--cpus", type=int, nargs=2, required=True, metavar=("CLIENT", "SERVER"))
    args = parser.parse_args()
    if not __debug__:
        parser.error("run with assertions enabled")
    capture(args.keep, *args.cpus)
