"""Join native Rattle slot events to #103's busy-client and queued-writer schedules."""
import argparse
from contextlib import ExitStack, closing
from dataclasses import dataclass
import json
from pathlib import Path
from runpy import run_path
import socket
import time

from conformance import run
from evidence.rattle_probe import PROJECT, ROOT
from tests.interop import server
from tests.library import idle_slots as clients
from tests.server.admission.rattle_probe import compile_probe

SLOTS = clients.SLOTS["rattle"]
MS = 1_000_000
DELAY = .8
CASE = next(c for c in json.loads(run.CASES.read_text())["cases"] if c["id"] == "pressure.progress")
DRAINS = (True, False)


@dataclass(frozen=True)
class Event:
    ns: int
    name: str
    value: int


class EarlyRetirement(AssertionError):
    pass


class ExtraAdmission(AssertionError):
    pass


def events(log):
    """Order samples from Door's clock, not the order threads wrote the log."""
    rows = []
    for line in log.read_text().splitlines():
        ns, worker, name, value = line.split()
        rows.append((int(ns), int(worker), name, int(value)))
    by_worker, peers, active = {}, {}, set()
    for ns, worker, name, value in sorted(rows, key=lambda row: row[0]):
        if name == "accept":
            assert worker not in by_worker and value not in peers, "ambiguous worker or peer"
            by_worker[worker] = value
            peers[value] = []
        port = by_worker[worker]
        own = peers[port]
        if name == "enter":
            assert own[-1].name == "accept"
            active.add(port)
            if len(active) > SLOTS:
                raise ExtraAdmission(f"{len(active)} concurrent owners at {ns} ns, including {port}")
        elif name == "leave":
            active.remove(port)
            del by_worker[worker]
        elif name != "accept":
            assert name in ("idle", "read", "buffered", "retire") and port in active
            if name == "retire":
                # value is the exact mark that the successful compare/exchange consumed.
                assert own[-1] == Event(value, "idle", 0), f"retired active peer {port}: {own[-3:]}"
                waited = ns - value
                if waited < clients.IDLE_MS * MS:
                    raise EarlyRetirement(f"port {port} retired after {waited/MS:.3f} ms")
            if name in ("read", "buffered"):
                assert not any(e.name == "retire" for e in own), f"read crossed retirement on {port}"
        own.append(Event(ns, name, value))
    return peers


def stamp(own, name):
    [event] = [e for e in own if e.name == name]
    return event.ns


def admission(peers, expected, port, waiting, retired):
    """Reconstruct the occupied slots just before this retirement."""
    owners = {}
    for key, own in peers.items():
        before = [event for event in own if event.ns < retired.ns]
        if before and before[-1].name not in ("accept", "leave"):
            owners[key] = before
    assert len(owners) == SLOTS and set(owners) == expected, (list(owners), expected)
    for key, before in owners.items():
        assert any(e.name in ("read", "buffered") for e in before), f"missing first read on {key}"
        if before[-1].name == "idle":
            assert before[-1].ns >= retired.value, f"{key} waited longer than {port}"
    new = peers[waiting]
    assert stamp(new, "accept") <= retired.ns <= stamp(peers[port], "leave") <= stamp(new, "enter")
    assert any(e.name == "read" for e in new)
    return owners


def succession(peers, trace):
    """Both responses were visible. Did the server ever own both sockets?"""
    old, new = peers[trace["old"]], peers[trace["new"]]
    [retired] = [e for e in old if e.name == "retire"]
    first = [e.ns for e in old if e.name in ("read", "buffered")]
    assert len(first) == (2 if "sent" in trace else 1) and first[-1] <= retired.value
    owners = admission(peers, {*trace["held"], trace["old"]}, trace["old"], trace["new"], retired)
    for port in trace["held"]:
        assert owners[port][-1].name in ("read", "buffered"), f"expected active request on {port}"
    assert sum(e.name == "retire" for own in peers.values() for e in own) == 1
    print(f"{trace['old']} read at {first[-1]} ns, idle from {retired.value} to {retired.ns} ns "
          f"({(retired.ns-retired.value)/MS:.3f} ms), left at {stamp(old, 'leave')} ns. "
          f"{trace['new']} entered at {stamp(new, 'enter')} ns.", flush=True)


def local(peer):
    return peer.getsockname()[1]


def one_idle(port, trace):
    """The seven other clients have each started a new request."""
    with ExitStack() as stack:
        held = [stack.enter_context(closing(clients.Client(port))) for _ in range(SLOTS)]
        for peer in held[:-1]:
            peer.get()
            peer.peer.sendall(clients.GET[:1])
        trace["held"] = [local(peer.peer) for peer in held[:-1]]
        old = held[-1]
        old.get()
        trace["old"] = local(old.peer)
        # Establish that the old reply has arrived, then delay reading it
        # until its replacement has been served. Only the client is late.
        trace["sent"] = time.monotonic_ns()
        old.peer.sendall(clients.GET)
        assert old.peer.recv(1, socket.MSG_PEEK) == b"H"
        trace["start"] = time.monotonic_ns()
        waiter = stack.enter_context(closing(clients.Client(port)))
        trace["new"] = local(waiter.peer)
        waiter.peer.sendall(clients.GET)
        waiter.reply()
        trace["reply"] = time.monotonic_ns()
        old.reply()
        trace["read"] = time.monotonic_ns()
        trace["attempt"] = time.monotonic_ns()
        try:
            old.peer.sendall(clients.GET)
            assert old.reader.read(1) == b""
        except (ConnectionResetError, BrokenPipeError):
            pass
        trace["eof"] = time.monotonic_ns()
        for peer in held[:-1]:
            peer.get(clients.GET[1:])


def pressure(port, trace, mode):
    case = dict(CASE, slots=SLOTS)
    address = ("127.0.0.1", port)
    large, small = run.resources(case, address)
    if mode == "immediate":
        run.recover(case, address, large, small, 1, DRAINS)
        return
    with run.pressure_queue(case, address, large, small, DRAINS) as (live, stalled, queued, _):
        run.finish(live[0], small)
        run.hold(live[0])
        if mode == "extra":
            # The altered server must give a valid ninth reply while both writers
            # remain stalled. Check actual overlap in the server log as well.
            ninth = run.waiting(queued, case["quietMs"] / 1000, 1)
            run.fixed(queued[ninth], small)
            trace["extra"] = local(ninth)
            return
        run.waiting(queued, case["quietMs"] / 1000, 0)
        trace["held"] = [local(pair[0]) for pair in live] + [local(stalled[0][1])]
        release, _ = stalled[1]
        release.close()
        old = run.waiting(queued, run.TIMEOUT, 1)
        trace.update(old=local(old), readable=time.monotonic_ns())
        [new] = [peer for peer in queued if peer != old]
        run.waiting([new], DELAY, 1)
        trace.update(new=local(new), second=time.monotonic_ns())
        run.waiting(queued, 0, 2)
        run.fixed(queued[old], small)
        assert queued[old].read(1) == b""
        run.fixed(queued[new], small)
        run.quick(new, queued[new], small)
        for pair in live:
            run.finish(pair, small)
        print(f"Delayed observer saw two replies {(trace['second']-trace['readable'])/MS:.3f} ms apart")


def busy_report(trace, peers):
    # These are separate monotonic clocks. Join by TCP port and request order,
    # never by subtracting a server timestamp from a client timestamp.
    for row in trace["clients"]:
        if "first" in trace and "failure" not in row:
            continue
        port = row["port"]
        own = peers[port]
        starts = [e for e in own if e.name in ("read", "buffered")]
        if "failure" in row:
            failed = row["failure"]["number"]
            retirement = [e for e in own if e.name == "retire"]
            detail = "no retirement recorded"
            if retirement:
                [event] = retirement
                expected = {client["port"] for client in trace["clients"]}
                admission(peers, expected, port, trace["waiter"]["port"], event)
                detail = f"retired after {(event.ns-event.value)/MS:.3f} ms idle"
            if failed:
                pause = row["sends"][failed] - row["replies"][failed-1]
                detail += f", client paused {pause/MS:.3f} ms after reading the preceding reply"
            print(f"port {port} failed at request {failed+1}, {len(starts)} starts, "
                  f"{detail}, last events {own[-4:]}", flush=True)
        elif "first" not in trace:
            assert len(starts) == len(row["replies"]) == clients.BUSY_ROUNDS + 1
    if "first" not in trace:
        assert len(trace["clients"]) == SLOTS
        assert stamp(peers[trace["waiter"]["port"]], "enter") > 0


def capture(folder, app, mode, *, public=False):
    trace = {}
    log = folder / f"{mode}.log"
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        port = local(unused)
    try:
        with log.open("x") as output, server([app, str(port)], port, stderr=output):
            if mode in ("busy", "split"):
                clients.busy(port, SLOTS, trace=trace, split=mode == "split")
            elif mode in ("idle", "early"):
                one_idle(port, trace)
                if mode == "idle":
                    assert trace["eof"] - trace["sent"] >= clients.IDLE_MS * MS
                    assert trace["reply"] - trace["start"] < clients.LIMIT * 1_000 * MS
            else:
                pressure(port, trace, mode)
    except (AssertionError, OSError):
        if not public and "first" in trace:
            busy_report(trace, events(log))
        raise
    finally:
        (folder / f"{mode}.json").write_text(json.dumps(trace) + "\n")
    return trace, None if public else events(log)


def check(folder, hello, store, early, extra):
    trace, peers = capture(folder, hello, "idle")
    succession(peers, trace)
    capture(folder, store, "immediate")
    trace, peers = capture(folder, store, "delayed")
    succession(peers, trace)
    for mode, app, error in (("early", early, EarlyRetirement), ("extra", extra, ExtraAdmission)):
        try:
            capture(folder, app, mode)
        except error as caught:
            print(f"Rejected {mode}: {caught}", flush=True)
        else:
            raise AssertionError(f"{mode} control escaped")
    for mode in ("split", "busy"):
        trace, peers = capture(folder, hello, mode)
        busy_report(trace, peers)
        print(mode, len(trace["clients"]), "clients completed all replies", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for binaries and logs")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--replay", type=Path, nargs=4, metavar=("HELLO", "STORE", "EARLY", "EXTRA"),
                        help="reuse four already instrumented native builds")
    source.add_argument("--public", type=Path, nargs=2, metavar=("HELLO", "STORE"),
                        help="wire observations only, using ordinary builds")
    args = parser.parse_args()
    if not __debug__:
        parser.error("run without -O")
    folder = args.output
    folder.mkdir()
    if args.public:
        hello, store = args.public
        for mode in ("idle", "immediate", "delayed", "split", "busy"):
            app = store if mode in ("immediate", "delayed") else hello
            capture(folder, app, mode, public=True)
            print(mode, "passed on the wire", flush=True)
        return
    if args.replay:
        check(folder, *args.replay)
        return
    plan = run_path(str(ROOT / "evidence/check-rattle-plan.py"))
    graph = plan["query"](PROJECT)
    plan["audit"](graph, PROJECT)
    base = (PROJECT / "bazel-out").resolve().parent
    builds = [compile_probe(folder, graph, base, target, control) for target, control in
              (("hello", None), ("store", None), ("hello", "early"), ("store", "extra"))]
    check(folder, *builds)


if __name__ == "__main__":
    main()
