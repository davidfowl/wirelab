"""Positive control only. Delay one follow-up until its socket is readable."""
import argparse
import json
import os
from pathlib import Path
import select
import tempfile
import time
from unittest.mock import patch

from tests.library import idle_slots, busy_timeline as timeline
from tests.server.admission import busy_probe
from tests.server.admission.busy_gap.run import digest
from tests.server.admission.metrics import monitor
from .run import busy
from .report import check, prove, record

NAME = "delayed-observed-stamp"


def hold(port, slots, *, trace, split, original=idle_slots.busy):
    def before_send(peer):
        # No response outstanding here. Readability alone does not prove EOF.
        # Leave the bytes untouched for the normal client reply check.
        target = trace["clients"][0]
        if peer.getsockname()[1] == target["port"] and len(target["sends"]) == 2:
            start = time.monotonic_ns()
            ready, _, _ = select.select([peer], [], [], 5)
            trace["gate"] = dict(start=start, end=time.monotonic_ns(), ready=bool(ready),
                                 port=target["port"], waiter=trace["waiter"].get("start"))
    original(port, slots, trace=trace, split=split, before_send=before_send)


def capture(root, client, other):
    original = os.sched_getaffinity(0)
    if client == other or not {client, other} <= original:
        raise ValueError("expected separate CPUs")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as temp:
        app = busy_probe.build(Path(temp))
        hook = monitor.build(Path(temp))
        builds = {p.name: digest(p) for p in (app, app.with_name("Http11.dll"), hook)}
        settings = dict(client=client, other=other, builds=builds)
        (root / "builds.json").write_text(json.dumps(settings, indent=2) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            with patch.object(idle_slots, "busy", hold):
                busy(root / NAME, app, hook, other, False)
        finally:
            os.sched_setaffinity(0, original)


def validate(row):
    samples = list(check(row, NAME))
    gate = row["gate"]
    if "inconclusive" in row or not gate["ready"]:
        raise ValueError("missing pressure or socket readiness")
    target, = [m for m in row["misses"] if m["index"] == 0]
    if (target["number"] != 2 or target["order"] != "after verification"
            or target["worker"]["port"] != gate["port"]):
        raise ValueError("missing delayed retirement")
    worker = target["worker"]
    timeline.ordered(worker["received"], gate["start"], gate["waiter"], worker["poll"],
                     worker["decision_ns"], gate["end"], worker["follow"])
    # A FIN may be visible before the server logs Shutdown's return.
    if len(row["misses"]) != 1:
        raise ValueError("additional losses in delayed workload")
    return samples


def replay(root):
    settings = json.loads((root / "builds.json").read_text())
    folder = root / NAME
    row = record(folder, settings, NAME, "observed")
    row["gate"] = json.loads((folder / "clients.json").read_text()).get("gate")
    print(json.dumps(row), flush=True)
    prove(validate(row))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--cpus", nargs=2, type=int)
    args = parser.parse_args()
    if not __debug__ or bool(args.keep) != bool(args.cpus):
        parser.error("enable assertions and supply --cpus CLIENT SERVER only for capture")
    if args.keep:
        capture(args.keep, *args.cpus)
    replay(args.keep or args.replay)
