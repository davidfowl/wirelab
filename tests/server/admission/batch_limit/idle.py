"""One waiter or a held burst against the original silent 128-client schedule."""
from collections import Counter, defaultdict
from contextlib import ExitStack, closing
from io import BytesIO
from select import select
from time import monotonic_ns, sleep

from tests.library import idle_slots as clients, busy_timeline as timeline

SLOTS = clients.SLOTS["csharp"]
BURST = SLOTS // 8
MS = timeline.MS
TARGET = int(clients.LIMIT * 1_000 * MS)


def replies(pending):
    # Read whichever socket is ready, including partial replies. A slow first
    # accept must not move all the other completion markers past the target.
    deadline = monotonic_ns() + 15_000 * MS
    while pending:
        ready, _, _ = select(list(pending), [], [], max(0, deadline - monotonic_ns()) / 1e9)
        if not ready:
            break
        for peer in ready:
            row, data = pending[peer]
            try:
                chunk = peer.recv(4096)
                if chunk:
                    data.extend(chunk)
                    _, separator, body = data.partition(b"\r\n\r\n")
                    if not separator or len(body) < len(clients.HELLO):
                        continue
                    clients.response(BytesIO(data), 200, clients.HELLO)
                    row["received"] = monotonic_ns()
            except (OSError, AssertionError):
                pass  # A missing verified completion remains a failure.
            del pending[peer]


def measure(port, count):
    if count not in (1, BURST) or not __debug__:
        raise ValueError("expected one or sixteen waiters and enabled assertions")
    trace = dict(start_ns=monotonic_ns(), waiters=[])
    with ExitStack() as stack:
        def connect():
            return stack.enter_context(closing(clients.Client(port)))

        originals = []
        for size in (SLOTS - 1, 1):
            sleep(.1)
            originals.extend(connect() for _ in range(size))
        trace["ports"] = [c.peer.getsockname()[1] for c in originals]
        sleep(.6)
        trace["early"] = sum(c.closed() for c in originals)

        pending = {}
        for _ in range(count):
            start = monotonic_ns()
            client = connect()
            row = dict(start=start, connected=monotonic_ns(), port=client.peer.getsockname()[1],
                       received=None)
            # In a burst the next G keeps the admitted waiter active. Keep
            # every socket open through verification so no slot can recycle.
            client.peer.sendall(clients.GET + (clients.GET[:1] if count > 1 else b""))
            row["sent"] = monotonic_ns()
            trace["waiters"].append(row)
            pending[client.peer] = row, bytearray()
        replies(pending)
        sleep(clients.SETTLE)
        trace["closed"] = [i for i, c in enumerate(originals) if c.closed()]
        trace["checked_ns"] = monotonic_ns()
        trace["kept"] = 0
        for i, client in enumerate(originals):
            if i not in trace["closed"]:
                try:
                    client.get()
                    trace["kept"] += 1
                except (OSError, AssertionError):
                    pass
    trace["end_ns"] = monotonic_ns()
    return trace


def timing(waiters):
    times = [w["received"] - w["start"] for w in waiters if w["received"] is not None]
    return dict(late=sum(t >= TARGET for t in times), max_ms=max(times) / MS if times else None)


def extract(trace, events):
    ports = trace["ports"]
    waiters = [dict(w) for w in trace["waiters"]]
    if len(ports) != SLOTS or len(set(ports + [w["port"] for w in waiters])) != SLOTS + len(waiters):
        raise ValueError("missing or ambiguous client identity")
    groups = defaultdict(list)
    for e in sorted(events, key=lambda e: e.ns):
        groups[e.port].append(e)
    polls = [e.ns for e in groups[0] if e.name == "queued" and e.slot == -1]
    claims, owners = [], set()
    marked = 0
    eligible = 0
    for i, port in enumerate(ports):
        own = groups[port]
        if not any(e.name == "accept" for e in own):
            continue
        slot = timeline.connection(own, SLOTS).slot
        if slot in owners:
            raise ValueError("original clients shared a slot")
        owners.add(slot)
        first = next((e for e in own if e.name == "idle"), None)
        if first:
            if first.ns // MS != first.value:
                raise ValueError("incorrect idle stamp")
            if first.ns <= waiters[0]["start"]:
                marked += 1
                if polls and first.value <= polls[0] // MS - clients.IDLE_MS:
                    eligible += 1
        names = {e.name for e in own}
        if not polls or not {"idle", "candidate", "retire", "read_cancel", "shutdown", "close", "release"} <= names:
            continue
        mark, poll, candidate, cas = timeline.decision(own, polls)
        times = {name: timeline.one(own, name).ns for name in ("read_cancel", "shutdown", "close", "release")}
        claims.append(dict(index=i, port=port, slot=slot, mark=mark.ns, stamp=mark.value, poll=poll,
                           scan=candidate.extra, candidate=candidate.ns, decision_ns=cas.ns,
                           observed=cas.extra, **times))
    for w in waiters:
        own = groups[w["port"]]
        accepted = timeline.connection(own, SLOTS) if any(e.name == "accept" for e in own) else None
        respond = timeline.one(own, "respond") if any(e.name == "respond" for e in own) else None
        w.update(slot=accepted.slot if accepted else None, accept=accepted.ns if accepted else None,
                 respond=respond.ns if respond else None)
    counters = Counter(e.name for own in groups.values() for e in own)
    row = {key: trace[key] for key in ("start_ns", "end_ns", "checked_ns", "early", "closed", "kept")}
    row.update(count=len(waiters), displaced=len(row["closed"]), eligible=eligible, owners=len(owners),
               marked=marked,
               waiters=waiters, claims=claims, polls=len(polls), poll_ns=polls,
               decisions=counters["retire"] + counters["reject"], retirements=counters["retire"],
               sent_by_poll=sum(w["sent"] <= polls[0] for w in waiters) if polls else 0, **timing(waiters))
    row["missing"] = missing(row)
    return row


def missing(row):
    claimed = {c["index"] for c in row["claims"]}
    return (SLOTS - row["marked"] + len(set(row["closed"]) ^ claimed)
            + row["decisions"] - len(claimed) + int(not row["polls"])
            + sum(None in (w["accept"], w["respond"], w["received"]) for w in row["waiters"]))


def validate(row, count, single):
    polls, waiters, claims = row["poll_ns"], row["waiters"], row["claims"]
    closed = row["closed"]
    for values in (polls, closed, *(c.values() for c in claims), *(w.values() for w in waiters)):
        if any(t is not None and (type(t) is not int or t < 0) for t in values):
            raise ValueError("invalid idle observation")
    if (count not in (1, BURST) or len(waiters) != row["count"] or count != len(waiters)
            or not 0 <= row["eligible"] <= row["marked"] <= row["owners"] <= SLOTS
            or not 0 <= row["early"] <= row["displaced"] == len(closed)
            or not 0 <= row["kept"] <= SLOTS - len(closed)
            or closed != sorted(set(closed)) or any(i not in range(SLOTS) for i in closed)
            or not len(claims) <= row["retirements"] <= row["decisions"]
            or row["polls"] != len(set(polls)) or polls != sorted(polls)
            or row["missing"] != missing(row) or any(row[k] != v for k, v in timing(waiters).items())):
        raise ValueError("inconsistent idle totals")
    ports = [p["port"] for p in waiters + claims]
    if len(set(ports)) != len(ports) or any(not 0 < port <= 65535 for port in ports):
        raise ValueError("ambiguous peer")
    start, checked, end = row["start_ns"], row["checked_ns"], row["end_ns"]
    if "server" in row:
        timeline.ordered(row["server"]["start_ns"], start, end, row["server"]["end_ns"])
    timeline.ordered(start + 800 * MS, waiters[0]["start"])
    if polls:
        timeline.ordered(waiters[0]["start"], *polls, checked)
    if row["sent_by_poll"] != sum(w["sent"] <= polls[0] for w in waiters if polls):
        raise ValueError("wrong burst timing")
    slots = {c["slot"]: c for c in claims}
    if len(slots) != len(claims) or len({c["index"] for c in claims}) != len(claims):
        raise ValueError("duplicate retirement")
    for c in claims:
        if (c["slot"] not in range(SLOTS) or c["index"] not in range(SLOTS)
                or not c["mark"] // MS == c["stamp"] == c["observed"]
                or not c["poll"] // MS <= c["scan"] <= c["candidate"] // MS
                or c["scan"] - c["stamp"] < clients.IDLE_MS
                or c["poll"] != max((p for p in polls if p <= c["candidate"]), default=None)):
            raise ValueError("unmatched or early retirement")
        timeline.ordered(start, *(c[k] for k in ("mark", "poll", "candidate", "decision_ns", "read_cancel",
                                                 "shutdown", "close", "release")), end)
    if any(n > (1 if single else BURST) for n in Counter(c["poll"] for c in claims).values()):
        raise ValueError("exceeded scan budget")
    seen = set()
    previous = start
    for w in waiters:
        timeline.ordered(previous, w["start"], w["connected"], w["sent"], checked, end)
        previous = w["sent"]
        slot = w["slot"]
        if (slot is None) != (w["accept"] is None):
            raise ValueError("missing waiter identity")
        if slot is not None:
            if slot not in range(SLOTS) or slot in seen or (slot not in slots and not row["missing"]):
                raise ValueError("wrong or recycled waiter slot")
            seen.add(slot)
            if slot in slots:
                timeline.ordered(slots[slot]["release"], w["accept"])
        timeline.ordered(*(t for t in (w["start"], w["accept"], w["respond"], w["received"], checked)
                           if t is not None))
        if w["respond"] is not None:
            timeline.ordered(w["connected"], w["respond"])
        if w["received"] is not None:
            timeline.ordered(waiters[-1]["sent"], w["received"])


def failed(row):
    # An isolated or burst launch can satisfy the service target without
    # exercising the model's full initial population and arrival schedule.
    return bool(row["early"] or row["missing"] or row["kept"] + row["displaced"] != SLOTS
                or row["eligible"] != SLOTS or row["sent_by_poll"] != row["count"]
                or SLOTS - 1 in row["closed"] or not row["count"] <= row["displaced"] <= BURST
                or (row["count"] == 1 and row["late"]))
