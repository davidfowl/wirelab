"""Delay *reading* a complete reply, then request a 30 ms pause (#147)."""
import argparse
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from tests.interop import server
from tests.library import busy_timeline as timeline, idle_slots
from tests.library.outcomes import free_port
from tests.server.admission import busy_probe
from tests.server.admission.busy_gap.validate import final_wait

MS = timeline.MS
PAUSE = idle_slots.BUSY_PAUSE_MS * MS
HOLD = 2 * idle_slots.IDLE_MS * MS


def exercise(port, log, trace, pressure):
    with ExitStack() as stack:
        old = stack.enter_context(closing(idle_slots.Client(port)))
        peer = old.peer.getsockname()[1]
        client = dict(port=peer, sends=[time.monotonic_ns()], sent=[], replies=[])
        trace["clients"] = [client]
        old.peer.sendall(idle_slots.GET)
        timeline.until(log, peer, "replied")
        if pressure:
            # Keep the first response unread while the waiter takes this slot.
            timing = trace["waiter"] = dict(start=time.monotonic_ns())
            waiter = stack.enter_context(closing(idle_slots.Client(port)))
            timing.update(connected=time.monotonic_ns(), port=waiter.peer.getsockname()[1])
            waiter.peer.sendall(idle_slots.GET)
            timing["sent"] = time.monotonic_ns()
            timeline.until(log, peer, "close")
            waiter.reply()
            timing["received"] = time.monotonic_ns()
        else:
            time.sleep(HOLD / 1e9)

        client["begin_read"] = time.monotonic_ns()
        old.reply()
        client["replies"].append(time.monotonic_ns())
        time.sleep(PAUSE / 1e9)
        client["sends"].append(time.monotonic_ns())
        old.peer.sendall(idle_slots.GET)
        client["sent"].append(time.monotonic_ns())
        try:
            old.reply()
        except AssertionError as exc:
            trace["first"] = dict(index=0, number=1, failed=time.monotonic_ns(), error=repr(exc))
            if not pressure or repr(exc) != "AssertionError(b'')":
                raise
        else:
            client["replies"].append(time.monotonic_ns())
            if pressure:
                raise AssertionError("reply after send shutdown")


def capture(folder):
    folder.mkdir(parents=True)
    for early, cases in ((False, ("pressure", "free")), (True, ("early",))):
        with TemporaryDirectory(dir=folder) as work:
            app = busy_probe.build(Path(work), short_timer=early)
            for case in cases:
                dest = folder / case
                dest.mkdir()
                port = free_port()
                log = dest / "server.log"
                trace = dict(mode="free" if case == "free" else "late", policy="cancel-read")
                try:
                    with log.open("x") as output, server(
                        ["dotnet", app, str(port), "1"], port, stderr=output,
                        env=dict(os.environ, HTTP11_BUSY_CASE=trace["mode"])
                    ):
                        exercise(port, log, trace, case != "free")
                finally:
                    (dest / "clients.json").write_text(json.dumps(trace) + "\n")


def check(folder, case):
    trace = json.loads((folder / "clients.json").read_text())
    rows = sorted(timeline.events(folder / "server.log"), key=lambda r: r.ns)
    client, = trace["clients"]
    own = [r for r in rows if r.port == client["port"]]
    incumbent = timeline.connection(own, 1)
    previous = timeline.exchange(own, client, 0)
    first, follow = client["sends"]
    sent, = client["sent"]
    begin, received = client["begin_read"], client["replies"][0]
    timeline.ordered(first, previous["replied"], begin, received, received + PAUSE, follow, sent)
    if follow - received >= idle_slots.IDLE_MS * MS:
        raise ValueError("inconclusive: client did not make a short follow-up")
    if trace["policy"] != "cancel-read":
        raise ValueError("wrong cancellation policy")
    if case == "free":
        if trace["mode"] != "free" or "first" in trace or "waiter" in trace or len(client["replies"]) != 2:
            raise ValueError("expected two successful exchanges without a waiter")
        if any(r.ns >= incumbent.ns and r.name in ("queued", "candidate", "retire") for r in rows):
            raise ValueError("unexpected pressure in free control")
        timeline.ordered(previous["replied"] + HOLD, begin)
        timeline.ordered(sent, client["replies"][1])
        timeline.exchange(own, client, 1)
        return

    # Check both peers through EOF even on the altered build. The shared
    # decision checker can raise EarlyRetirement before inspecting teardown.
    timing = trace["waiter"]
    waiter = [r for r in rows if r.port == timing["port"]]
    accepted = timeline.connection(waiter, 1)
    timeline.ordered(previous["replied"], timing["start"], timing["connected"],
                     timing["sent"], timing["received"])
    timeline.ordered(timing["start"], accepted.ns, timeline.one(waiter, "respond").ns,
                     timing["received"], begin)
    names = ("candidate", "retire", "read_cancel", "shutdown", "close", "release")
    candidate = timeline.one(own, "candidate")
    mark, = [r for r in own if r.name == "idle" and r.value == candidate.value]
    final_wait(own, mark.ns, 1)
    if len(client["replies"]) != 1 or trace["first"]["index"] != 0 or trace["first"]["number"] != 1:
        raise ValueError("wrong failed exchange")
    poll = max(r.ns for r in rows if r.name == "queued" and r.slot == -1 and r.port == 0 and r.ns <= candidate.ns)
    timeline.ordered(timing["start"], poll)
    timeline.ordered(previous["replied"], mark.ns, poll, *(timeline.one(own, name).ns for name in names), accepted.ns)
    if any(r.name == "read" and r.value > 0 and r.ns > previous["read"] for r in own):
        raise ValueError("second request already read")
    failure = trace["first"]
    if trace["mode"] != "late" or failure["error"] != "AssertionError(b'')":
        raise ValueError("expected EOF on the second request")
    timeline.ordered(sent, failure["failed"])
    try:
        observation = timeline.inspect(trace, rows)
    except timeline.EarlyRetirement as error:
        if case != "early":
            raise
        print("Altered timer rejected", error)
        return
    if case == "early":
        raise ValueError("altered timer did not produce an early retirement")
    return observation


def replay(folder):
    pressure = check(folder / "pressure", "pressure")
    check(folder / "free", "free")
    check(folder / "early", "early")
    return pressure


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--keep", type=Path)
    action.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("run with assertions enabled")
    if args.keep:
        capture(args.keep)
    print(json.dumps(replay(args.keep or args.replay)))
