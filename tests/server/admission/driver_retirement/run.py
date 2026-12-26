"""Pair #155's drivers with #4 worker observations on one fixed build."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import platform
import tempfile
import time
from unittest.mock import patch

from tests.library import idle_slots
from tests.server.admission import busy_probe
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.drivers import event_loop, run as drivers
from tests.server.admission.metrics import monitor
from tests.server.admission.receipt_order import run as receipt


def schedule():
    for name, case, driver in drivers.schedule():
        yield name, "observed" if case == "ordinary" else "pipelined", driver


@contextmanager
def finish_logging(folder, seconds):
    """Keep the listener alive after the final meter sample for a bounded drain."""
    original = receipt.server

    @contextmanager
    def server(*args, **kwargs):
        with original(*args, **kwargs) as proc:
            yield proc
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                # Include the health probe and waiter. Replay checks individual identities.
                count = (folder / "server.log").read_bytes().count(b" release ")
                if count >= drivers.progress.SLOTS + 2:
                    break
                time.sleep(0.01)

    with patch.object(receipt, "server", server):
        yield


def capture(root, client, server, drain=False):
    if root.resolve().is_relative_to(Path(__file__).resolve().parents[4]):
        raise ValueError("keep raw traces outside the repository")
    original = os.sched_getaffinity(0)
    if client == server or not {client, server} <= original:
        raise ValueError("select two available CPUs")
    if time.get_clock_info("monotonic").implementation != "clock_gettime(CLOCK_MONOTONIC)":
        raise RuntimeError("expected Linux monotonic clock")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        app = busy_probe.build(Path(tmp))
        hook = monitor.build(Path(tmp))
        files = [app, app.with_name("Http11.dll"), hook, Path(idle_slots.__file__), Path(event_loop.__file__)]
        hashes = {f.name: digest(f) for f in files}
        settings = dict(client=client, other=server, python=platform.python_version(), builds=hashes)
        if drain:
            settings["drain_ms"] = 1000
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            for name, case, driver in schedule():
                print("Capturing", name, flush=True)
                # Use the logged launcher without its receive timestamp wrapper.
                with patch.object(receipt, "measure", return_value=drivers.measure(driver)):
                    with finish_logging(root / name, 1 if drain else 0):
                        receipt.busy(root / name, app, hook, server, case == "pipelined")
                if hashes != {f.name: digest(f) for f in files}:
                    raise RuntimeError("build or client changed during capture")
        finally:
            os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=Path, required=True)
    parser.add_argument("--cpus", nargs=2, type=int, required=True, metavar=("CLIENT", "SERVER"))
    parser.add_argument("--drain", action="store_true", help="allow up to one second for teardown logs")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    capture(args.keep, *args.cpus, drain=args.drain)
