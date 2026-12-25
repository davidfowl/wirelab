"""Check for EOF before the next whole GET, without skipping a send."""
import argparse
import json
import os
from pathlib import Path
import socket
import tempfile
import time

from tests.library import busy_progress as progress
from tests.server.admission.busy_gap import report, run
from tests.server.admission.metrics import monitor


def peek(peer):
    # A Python socket with a positive timeout polls before recv, even with
    # MSG_DONTWAIT. Only this client's own thread uses the socket.
    timeout = peer.gettimeout()
    start = time.monotonic_ns()
    peer.setblocking(False)
    try:
        state = "data" if peer.recv(1, socket.MSG_PEEK) else "eof"
    except BlockingIOError:
        state = "pending"
    except OSError as error:
        # A peek may consume a pending socket error. Never count it as EOF.
        state = "error"
        return dict(start=start, end=time.monotonic_ns(), state=state, errno=error.errno)
    finally:
        peer.settimeout(timeout)
    return dict(start=start, end=time.monotonic_ns(), state=state)


def schedule():
    for name, where, case in run.schedule():
        split, observed = progress.CASES[case]
        if not split:
            yield name.split("-")[0] + "-" + where + ("-peek" if observed else "-plain"), where, observed


def capture(root, client, other):
    original = os.sched_getaffinity(0)
    if client == other or not {client, other} <= original:
        raise ValueError("choose two distinct available CPUs")
    root.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as tmp:
        hook = monitor.build(Path(tmp))
        app = Path(progress.COMMAND[1])
        settings = dict(client=client, other=other, meter=run.digest(hook),
                        app=run.digest(app), library=run.digest(app.with_name("Http11.dll")))
        (root / "builds.json").write_text(json.dumps(settings) + "\n")
        try:
            os.sched_setaffinity(0, {client})
            for name, where, observed in schedule():
                folder = root / name
                start = time.process_time_ns()
                progress.workload(folder, split=False, hook=hook, before_send=peek if observed else None,
                                  server_cpu=other if where == "apart" else client)
                (folder / "client.cpu").write_text(str(time.process_time_ns() - start))
        finally:
            os.sched_setaffinity(0, original)


def check_peer(peer, observed):
    if ("peeks" in peer) != observed:
        raise ValueError("wrong observation mode")
    if not observed:
        return []
    events = []
    for number, (sample, send) in enumerate(zip(peer["peeks"], peer["sends"][1:], strict=True), 1):
        previous = peer["replies"][number - 1] if number == 1 else peer["sleep"][number - 2][1]
        if any(type(sample[key]) is not int for key in ("start", "end")):
            raise ValueError("invalid timestamp")
        progress.timeline.ordered(previous, sample["start"], sample["end"], send)
        state = sample["state"]
        if state not in ("pending", "data", "error", "eof"):
            raise ValueError("unknown socket observation")
        if state == "error":
            if type(sample.get("errno")) is not int or sample["errno"] <= 0:
                raise ValueError("missing socket error number")
        elif "errno" in sample:
            raise ValueError("unexpected socket error number")
        if state == "eof" and number < len(peer["replies"]):
            raise ValueError("verified another response after EOF")
        if state != "pending":
            events.append(dict(sample, number=number, port=peer["port"], send=send))
    return events


def replay(root):
    settings = json.loads((root / "builds.json").read_text())
    if settings["client"] == settings["other"]:
        raise ValueError("same CPU for both placements")
    missed = []
    for name, where, observed in schedule():
        folder = root / name
        result = report.trial(folder, settings, where, "ordinary")
        trace = json.loads((folder / "clients.json").read_text())
        progress.check_window(trace)
        peers = trace["clients"]
        events = [event for peer in peers for event in check_peer(peer, observed)]
        for miss in result["misses"]:
            peer = peers[miss["index"]]
            number = miss["number"]
            miss.update(port=peer["port"], send=peer["sends"][number],
                        sent=peer["sent"][number - 1] if number <= len(peer["sent"]) else None,
                        peek=peer["peeks"][number - 1] if observed else None)
        durations = [p["end"] - p["start"] for peer in peers for p in peer.get("peeks", [])]
        print(json.dumps(dict(name=name, events=events, samples=len(durations),
                              peek_ms=progress.distribution(durations), **result)))
        if (events or result["failed"] or result["waiter_error"] is not None
                or "exception" in result or "inconclusive" in result):
            missed.append(name)
    if missed:
        raise SystemExit("Misses or incomplete observations in " + ", ".join(missed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--keep", type=Path)
    mode.add_argument("--replay", type=Path)
    parser.add_argument("--cpus", type=int, nargs=2)
    args = parser.parse_args()
    if not __debug__ or bool(args.keep) != bool(args.cpus):
        parser.error("enable assertions and give --cpus only with --keep")
    if args.keep:
        capture(args.keep, *args.cpus)
    replay(args.keep or args.replay)
