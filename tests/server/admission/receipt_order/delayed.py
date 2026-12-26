"""Positive control only. Delay one follow-up until its socket is readable."""
import argparse
from dataclasses import asdict
import json
import os
from pathlib import Path
import select
import tempfile
import time
from unittest.mock import patch

from tests.library import busy_progress as progress, idle_slots, busy_timeline as timeline
from tests.server.admission.busy_gap.validate import final_wait
from tests.server.admission.receive_stamps.stamps import bounds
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


def check_events(row, target):
    """Rebuild the selected retirement from the retained two socket histories."""
    trace = row["selected"]
    client, waiter = trace["client"], trace["waiter"]
    port = client["port"]
    events = sorted((timeline.Event(**e) for e in trace["events"]), key=lambda e: e.ns)
    own = [e for e in events if e.port == port]
    waiting = [e for e in events if e.port == waiter["port"]]
    w = target["worker"]
    if port != w["port"] or port == waiter["port"] or timeline.connection(own, progress.SLOTS).slot != w["slot"]:
        raise ValueError("different selected peer")
    accepted = timeline.connection(waiting, progress.SLOTS)
    timeline.ordered(waiter["start"], waiter["connected"], waiter["sent"], waiter["received"])
    timeline.ordered(waiter["start"], accepted.ns, timeline.one(waiting, "respond").ns, waiter["received"])
    if (accepted.slot != row["pressure"]["slot"] or accepted.ns != w["waiter_accept"] or
            waiter["start"] != row["gate"]["waiter"] or
            any(row[k] != v for k, v in progress.queue_delay(waiter, events).items())):
        raise ValueError("different waiting peer")
    polls = [e.ns for e in events if e.port == 0 and e.slot == -1 and e.name == "queued"]
    mark, poll, candidate, decision = timeline.decision(own, polls)
    final_wait(own, mark.ns, 2)
    selected = dict(mark=mark.ns, stamp=mark.value, poll=poll, scan=candidate.extra,
                    candidate=candidate.ns, decision=decision.name, decision_ns=decision.ns,
                    observed=decision.extra, follow=client["sends"][2], sent=client["sent"][1],
                    **timeline.exchange(own, client, 1))
    for key in ("read_cancel", "shutdown", "close", "release"):
        selected[key] = timeline.one(own, key).ns
    if (any(w[k] != v for k, v in selected.items()) or
            any(target[k] != v for k, v in client["failure"].items()) or
            client["sleep"][0] != target["sleep"] or
            trace["packets"][1] != target["previous"]["packet"]):
        raise ValueError("different selected exchange")
    if len(client["sends"]) != 3 or len(client["replies"]) != 2 or len(client["sent"]) != 2:
        raise ValueError("unexpected number of exchanges")
    for i, (packet, verified) in enumerate(zip(trace["packets"], client["replies"], strict=True)):
        bounds(row["before"], row["after"], packet, client["sends"][i], verified)
    timeline.ordered(client["sends"][0], client["replies"][0], client["sends"][1],
                     client["sent"][0], client["replies"][1], target["sleep"][1], row["gate"]["start"])


def validate(row):
    samples = list(check(row, NAME))
    gate = row["gate"]
    if "inconclusive" in row or not gate["ready"]:
        raise ValueError("missing pressure or socket readiness")
    target, = [m for m in row["misses"] if m["index"] == 0]
    if (target["number"] != 2 or target["order"] != "after verification"
            or target["worker"]["port"] != gate["port"]):
        raise ValueError("missing delayed retirement")
    check_events(row, target)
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
    trace = json.loads((folder / "clients.json").read_text())
    row["gate"] = trace.get("gate")
    client, waiter = trace["clients"][0], trace["waiter"]
    ports = {0, client["port"], waiter["port"]}
    row["selected"] = dict(client=client, waiter=waiter, packets=trace["packets"][str(client["port"])],
                           events=[asdict(e) for e in timeline.events(folder / "server.log") if e.port in ports])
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
