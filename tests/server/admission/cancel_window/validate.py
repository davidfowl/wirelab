"""Replay the single-slot cancellation window and its late-send control."""
from tests.library import busy_timeline as timeline, idle_slots
from tests.server.admission.busy_gap.validate import final_wait


def slot_history(rows):
    """The one-slot server accepts a startup probe, an incumbent and a waiter."""
    probe, owner, waiter = [e.port for e in rows if e.name == "accept"]
    if len({probe, owner, waiter}) != 3:
        raise ValueError("reused port makes slot ownership ambiguous")
    current = None
    for e in rows:
        if e.name == "queued":
            if (e.slot, e.port) != (-1, 0):
                raise ValueError("invalid listener marker")
            continue
        if e.slot != 0 or not 0 < e.port <= 65535:
            raise ValueError("invalid single-slot connection")
        if e.name == "accept":
            if current is not None:
                raise ValueError("overlapping owners of one slot")
            current = e.port
        # The watcher can return from Cancel after the worker released
        # its slot. Its event still names the original connection.
        if e.name == "cancelled" and e.port == owner:
            continue
        if e.port != current:
            raise ValueError("event outside the connection's ownership")
        if e.name == "release":
            current = None
    # The driver can stop the server once the waiter verifies its reply.
    return owner, waiter


def waiter_reply(rows):
    """The waiter sends one GET. The capture may end before its next idle read."""
    rows = sorted(rows, key=lambda e: e.ns)
    admitted = timeline.connection(rows, 1)
    if [e.name for e in rows[:6]] != ["accept", "idle", "read", "resume", "respond", "replied"]:
        raise ValueError("incomplete waiter exchange or early retirement")
    # Only the first read of a GET is logged. A shorter read can succeed.
    if not 0 < rows[2].value <= len(idle_slots.GET):
        raise ValueError("impossible waiter read size")
    if any(e.name in ("respond", "replied") or (e.name == "read" and e.value != 0)
           for e in rows[6:]):
        raise ValueError("unexpected second waiter request")
    return admitted


def check(trace, rows, *, expect_match=True):
    mode, client, waiter = trace["mode"], trace["client"], trace["waiter"]
    if mode not in ("window", "late"):
        raise ValueError("unknown cancellation schedule")
    ports = client["port"], waiter["port"]
    if ports[0] == ports[1] or not all(type(p) is int and 0 < p <= 65535 for p in ports):
        raise ValueError("expected two different TCP peers")
    initial, follow = client["sends"]
    received, = client["replies"]
    sent, eof = client["sent"], client["eof"]
    times = (initial, received, waiter["start"], waiter["connected"], waiter["sent"], follow,
             sent, eof, waiter["received"])
    if any(type(t) is not int or t < 0 for t in times):
        raise ValueError("invalid client clock sample")
    timeline.ordered(*times)

    rows = sorted(rows, key=lambda e: e.ns)
    own = [e for e in rows if e.port == client["port"]]
    waiting = [e for e in rows if e.port == waiter["port"]]
    accepted = timeline.connection(own, 1)
    admitted = waiter_reply(waiting)
    if slot_history(rows) != ports:
        raise ValueError("wrong incumbent or waiter")
    polls = [e.ns for e in rows if e.name == "queued" and e.slot == -1 and e.port == 0]
    mark, poll, candidate, claim = timeline.decision(own, polls)
    if claim.name != "retire":
        raise ValueError("watcher did not claim the selected wait")
    final_wait(own, mark.ns, 1)
    previous = timeline.exchange(own, client, 0)
    # The first idle read completed. The second was cancelled. Extra
    # transitions at the exact tick of the mark also contradict this history.
    if not 0 < timeline.one(own, "read").value <= len(idle_slots.GET):
        raise ValueError("impossible initial read size")
    timeline.one(own, "resume")
    first, last = [e for e in own if e.name == "idle"]
    if last != mark:
        raise ValueError("expected cancellation of the second wait")
    timeline.ordered(first.ns, previous["read"])

    empty = timeline.one(rows, "empty")
    if empty.port != client["port"] or empty.value != 0 or empty.extra != mark.value:
        raise ValueError("wrong availability sample or selected wait")
    if any(e.name == "readable" for e in own):
        raise ValueError("unexpected readable candidate")
    timeline.ordered(previous["replied"], mark.ns, poll, empty.ns, candidate.ns, claim.ns)
    if candidate.extra > empty.ns // timeline.MS:
        raise ValueError("availability sampled before the scan")
    timeline.ordered(waiter["start"], poll)
    # Cancel() can return on the watcher before or after the worker sees
    # cancellation. Neither timestamp alone means receive has shut down.
    timeline.ordered(claim.ns, timeline.one(own, "cancelled").ns)
    cancel, shutdown, close, release = (timeline.one(own, name).ns for name in
                                        ("read_cancel", "shutdown", "close", "release"))
    timeline.ordered(claim.ns, cancel, shutdown, close, release, admitted.ns)
    # Send shutdown is logged *after* the syscall. EOF can precede that log.
    timeline.ordered(shutdown, eof)

    # Keep sequential worker order even on equal clock samples. Require
    # distinct samples for the cross-process boundaries claimed by the replay.
    peek = None
    if mode == "window":
        event = timeline.one(rows, "peek")
        if event.port != client["port"] or (event.value, event.extra) != (len(idle_slots.GET), int(expect_match)):
            raise ValueError("expected the exact follow-up GET on the selected socket")
        peek = event.ns
        # Delivery can precede the return of the client's sendall.
        if not cancel < follow < peek:
            raise ValueError("send not strictly between cancellation and peek")
        timeline.ordered(peek, shutdown)
    else:
        if any(e.name == "peek" for e in rows):
            raise ValueError("unexpected peek in the late control")
        if close >= follow:
            raise ValueError("send not strictly after the close marker")

    dispatch = timeline.one(waiting, "respond").ns
    # The waiter initiates its GET after connect, but sendall may return
    # later than dispatch. The server must have read this connection.
    timeline.ordered(admitted.ns, dispatch, waiter["received"])
    timeline.exchange(waiting, dict(sends=[waiter["connected"]], replies=[waiter["received"]]), 0)
    timeline.ordered(dispatch, timeline.one(waiting, "replied").ns)
    return dict(mode=mode, port=accepted.port, slot=accepted.slot, mark=mark.ns, stamp=mark.value,
                poll=poll, scan=candidate.extra, ticks=candidate.extra - mark.value, empty=empty.ns,
                candidate=candidate.ns, decision_ns=claim.ns, read_cancel=cancel, follow=follow,
                sent=sent, peek=peek, shutdown=shutdown, close=close, release=release, eof=eof,
                waiter_accept=admitted.ns, waiter_ns=waiter["received"] - waiter["start"])
