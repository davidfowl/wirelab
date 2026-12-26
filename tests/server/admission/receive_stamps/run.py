"""Run the original threaded workload with or without Linux receive stamps."""
import argparse
import io
import json
import os
from pathlib import Path
import platform
import tempfile
import time
from unittest.mock import patch

from tests.library import busy_progress as progress, idle_slots
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.drivers.run import throttle_count
from tests.server.admission.metrics import monitor
from .stamps import StampedReader, clock


def schedule():
    for pair in range(1, 5):
        for case in (("ordinary", "active") if pair % 2 else ("active", "ordinary")):
            modes = ("plain", "stamp")
            for mode in modes if pair in (1, 4) else reversed(modes):
                yield f"{pair}-{case}-{mode}", case, mode


def observed(port, slots, *, trace, split, before_send=None, before_read=None):
    packets = {}

    class Client(idle_slots.Client):
        def __init__(self, port):
            super().__init__(port)
            self.reader.close()
            self.reader = io.BufferedReader(StampedReader(self.peer))
            self.packets = []
            packets[self.peer.getsockname()[1]] = self.packets

        def reply(self):
            if before_read is not None:
                before_read(self.peer, len(self.packets))
            self.reader.raw.last = None
            result = super().reply()
            self.packets.append(self.reader.raw.last)
            return result

    # The original worker pool exits before restoring Client. There is one
    # driver per process. Only the reader and recording change.
    with patch.object(idle_slots, "Client", Client):
        trace["before"] = clock()
        try:
            # Some existing drivers replace busy with a fixed-signature control.
            options = {} if before_send is None else {"before_send": before_send}
            idle_slots.busy(port, slots, trace=trace, split=split, **options)
        finally:
            trace["after"] = clock()
            trace["packets"] = packets


def measure(mode):
    def driver(port, slots, *, trace, split):
        trace["reader"] = mode
        before = throttle_count()
        start = time.process_time_ns()
        try:
            run = observed if mode == "stamp" else idle_slots.busy
            run(port, slots, trace=trace, split=split)
        finally:
            trace["client_cpu_ns"] = time.process_time_ns() - start
            trace["throttles"] = None if before is None else throttle_count() - before
    return driver


def capture(root, client, server):
    original = os.sched_getaffinity(0)
    if client == server or not {client, server} <= original:
        raise ValueError("choose two distinct available CPUs")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        hook = monitor.build(Path(tmp))
        app = Path(progress.COMMAND[1])
        builds = {f.name: digest(f) for f in (app, app.with_name("Http11.dll"), hook)}
        settings = dict(client=client, other=server, python=platform.python_version(),
                        system=platform.platform(), builds=builds)
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            for name, case, mode in schedule():
                print("Capturing", name, flush=True)
                folder = root / name
                progress.workload(folder, split=progress.CASES[case][0], hook=hook,
                                  server_cpu=server, driver=measure(mode))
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
        parser.error("use assertions and specify --cpus CLIENT SERVER only with --keep")
    if args.keep:
        capture(args.keep, *args.cpus)
    from .report import replay
    replay(args.keep or args.replay)
