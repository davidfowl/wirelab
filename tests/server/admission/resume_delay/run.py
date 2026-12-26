"""Compare the original native wake marker to explicit CPython restore brackets."""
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
from tests.server.admission.sleep_return import native as earlier
from tests.server.admission.sleep_return.run import adapted
from . import native


def schedule():
    for block in range(1, 5):
        cases = ("observed", "pipelined")
        arms = ("wake", "restore")
        for case in (cases if block % 2 else cases[::-1]):
            for arm in (arms if block in (1, 4) else arms[::-1]):
                yield f"{block}-{case}-{arm}", case, arm


def capture(root, client, server):
    original = os.sched_getaffinity(0)
    if client == server or not {client, server} <= original:
        raise ValueError("choose two available CPUs")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        app = busy_probe.build(work)
        hook = monitor.build(work)
        wake, restore = earlier.build(work), native.build(work)
        drivers = dict(wake=adapted(earlier.load(wake)), restore=adapted(native.load(restore)))
        files = [app, app.with_name("Http11.dll"), hook, wake, restore, Path(idle_slots.__file__)]
        settings = dict(client=client, other=server, system=platform.platform(), python=platform.python_version(),
                        builds={p.name: digest(p) for p in files})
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
