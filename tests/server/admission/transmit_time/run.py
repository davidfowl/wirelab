"""Pair ordinary and TX-observed clients against the same private .NET probe."""
import argparse
import json
import os
from pathlib import Path
import platform
import select
import tempfile
import time
from unittest.mock import patch

from tests.library import idle_slots
from tests.server.admission import busy_probe
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.drivers.run import throttle_count
from tests.server.admission.metrics import monitor
from tests.server.admission.receipt_order import run as receipt
from tests.server.admission.receive_stamps.stamps import clock
from . import tx


def schedule():
    for block in range(1, 5):
        for case in (("observed", "pipelined") if block % 2 else ("pipelined", "observed")):
            for mode in (("tx", "plain") if block in (1, 4) else ("plain", "tx")):
                yield f"{block}-{case}-{mode}", case, mode


def observed(port, slots, *, trace, split):
    packets = {}

    class Client(idle_slots.Client):
        def __init__(self, port):
            super().__init__(port)
            tx.enable(self.peer)
            self.records = []
            key = self.peer.getsockname()[1]
            if key in packets:
                raise ValueError("reused local port")
            packets[key] = self.records

        def reply(self):
            # Leave sendall and the workload's post-send sample untouched.
            # A pending error-queue notification would make CPython's timed
            # recv poll spin. Drain before blocking on the normal queue.
            reports = tx.drain(self.peer)
            if not reports:
                poll = select.poll()
                poll.register(self.peer, select.POLLIN)
                poll.poll(15000)
                reports = tx.drain(self.peer)
            self.records.extend(reports)
            return super().reply()

        def close(self):
            try:
                self.records.extend(tx.drain(self.peer))
            finally:
                super().close()

    with patch.object(idle_slots, "Client", Client):
        trace["before"] = clock()
        try:
            idle_slots.busy(port, slots, trace=trace, split=split)
        finally:
            trace["after"] = clock()
            trace["tx"] = packets


def measure(mode):
    def driver(port, slots, *, trace, split):
        trace["client_mode"] = mode
        before = throttle_count()
        start = time.process_time_ns()
        try:
            send = observed if mode == "tx" else idle_slots.busy
            send(port, slots, trace=trace, split=split)
        finally:
            trace["client_cpu_ns"] = time.process_time_ns() - start
            trace["throttles"] = None if before is None else throttle_count() - before
    return driver


def capture(root, client, other):
    original = os.sched_getaffinity(0)
    if client == other or not {client, other} <= original:
        raise ValueError("choose two distinct available CPUs")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        app = busy_probe.build(Path(tmp))
        hook = monitor.build(Path(tmp))
        builds = {p.name: digest(p) for p in (app, app.with_name("Http11.dll"), hook)}
        settings = dict(client=client, other=other, builds=builds,
                        kernel=platform.release(), python=platform.python_version())
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            for name, case, mode in schedule():
                print("Capturing", name, flush=True)
                with patch.object(receipt, "measure", return_value=measure(mode)):
                    receipt.busy(root / name, app, hook, other, case == "pipelined")
        finally:
            os.sched_setaffinity(0, original)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--keep", type=Path)
    action.add_argument("--replay", type=Path)
    parser.add_argument("--cpus", type=int, nargs=2)
    args = parser.parse_args()
    if not __debug__ or bool(args.keep) != bool(args.cpus):
        parser.error("enable assertions and specify --cpus CLIENT SERVER only for capture")
    if args.keep:
        capture(args.keep, *args.cpus)
    from .report import replay
    replay(args.keep or args.replay)
