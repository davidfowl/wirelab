"""Join successful retirement claims to verified replies on the original socket."""
from collections import defaultdict

from tests.library import busy_progress as progress, busy_timeline as timeline, idle_slots

CAPACITY = idle_slots.SLOTS["csharp"]


def check(worker, split=False):
    """Recheck compact timestamps. Port ownership and ordinal joins require the raw trace."""
    fields = ("index", "number", "slot", "port", "stamp", "observed", "scan", "mark", "poll",
              "candidate", "decision_ns", "cancelled", "replied", "received", "follow",
              "read", "resume", "respond", "verified")
    if split:
        fields += ("previous_send", "prefix", "previous_respond", "read_bytes")
    elif "prefix" in worker:
        raise ValueError("unexpected split survivor")
    if any(type(worker.get(k)) is not int or worker[k] < 0 for k in fields):
        raise ValueError("invalid survivor fields")
    if not (worker["index"] < CAPACITY and worker["slot"] < CAPACITY and
            0 < worker["port"] <= 65535 and 1 <= worker["number"] <= progress.ROUNDS):
        raise ValueError("invalid survivor identity")
    ms = timeline.MS
    if not (worker["mark"] // ms == worker["stamp"] == worker["observed"] and
            worker["poll"] // ms <= worker["scan"] <= worker["candidate"] // ms and
            worker["scan"] - worker["stamp"] >= idle_slots.IDLE_MS):
        raise ValueError("ineligible retirement")
    timeline.ordered(*(worker[k] for k in ("replied", "mark", "poll", "candidate", "decision_ns", "cancelled")))
    timeline.ordered(worker["received"], worker["follow"], worker["respond"], worker["verified"])
    timeline.ordered(worker["mark"], worker["read"], worker["resume"], worker["respond"])
    timeline.ordered(worker["candidate"], worker["resume"])
    earliest = worker["follow"]
    if split:
        # The previous write also attempts this GET's G. The first idle
        # read can return that byte alone before the suffix is attempted.
        timeline.ordered(worker["previous_send"], worker["prefix"], worker["previous_respond"],
                         worker["received"])
        timeline.ordered(worker["previous_respond"], worker["replied"])
        if worker["number"] == 1 and worker["previous_send"] != worker["prefix"]:
            raise ValueError("initial GET and prefix must share one write")
        if not 1 <= worker["read_bytes"] <= len(idle_slots.GET) + (worker["number"] < progress.ROUNDS):
            raise ValueError("invalid split read size")
        if worker["read_bytes"] == 1:
            earliest = worker["prefix"]
    timeline.ordered(earliest, worker["read"])
    # The watcher logs cancellation after Cancel returns. A worker can
    # resume before that marker, even after a successful recheck.
    extra = worker.get("recheck_read")
    if worker.get("recheck") is not (extra is not None):
        raise ValueError("inconsistent recheck")
    if extra is not None:
        if type(extra) is not int:
            raise ValueError("invalid recheck timestamp")
        timeline.ordered(worker["decision_ns"], extra, worker["read"])
        timeline.ordered(earliest, extra)


def split_pair(rows, client, number, mark):
    sends, replies = client["sends"], client["replies"]
    if client.get("prefix") != sends[:progress.ROUNDS]:
        raise ValueError("wrong split schedule")
    responses = [e.ns for e in rows if e.name == "respond"]
    writes = [e.ns for e in rows if e.name == "replied"]
    prefix, suffix = sends[number - 1], sends[number]
    previous_send = sends[max(0, number - 2)]
    previous_start = responses[number - 1]
    start = responses[number]
    timeline.ordered(writes[number - 1], mark, start, writes[number])

    # The previous GET can start in a buffered G, without any idle read.
    # Its dispatch still needs its suffix. If the idle reader did run,
    # its first byte and any further bytes have separate send anchors.
    lower = writes[number - 2] if number > 1 else rows[0].ns
    timeline.ordered(lower, previous_start)
    if number > 1:
        timeline.ordered(previous_send, replies[number - 2], prefix)
    prior = [e for e in rows if lower <= e.ns <= previous_start]
    if number == 1 or any(e.name in ("idle", "read", "resume") for e in prior):
        first = timeline.one(prior, "read")
        if not 1 <= first.value <= len(idle_slots.GET):
            raise ValueError("previous read cannot include the selected GET")
        earliest = previous_send if first.value == 1 else prefix
        timeline.ordered(earliest, first.ns, timeline.one(prior, "resume").ns, previous_start)

    selected = [e for e in rows if writes[number - 1] <= e.ns <= start]
    read = timeline.one(selected, "read")
    previous = dict(replied=writes[number - 1], received=replies[number - 1])
    current = dict(send=suffix, read=read.ns, resume=timeline.one(selected, "resume").ns,
                   respond=start, replied=writes[number], received=replies[number])
    anchors = dict(prefix=prefix, previous_send=previous_send, previous_respond=previous_start,
                   read_bytes=read.value)
    return previous, current, anchors


def collect(trace, rows):
    split = trace["split"]
    groups = defaultdict(list)
    for row in sorted(rows, key=lambda e: e.ns):
        groups[row.port].append(row)
    clients = trace["clients"]
    ports = {p["port"] for p in clients}
    waiter = trace["waiter"]
    if len(ports) != len(clients) or waiter["port"] in ports:
        raise ValueError("ambiguous client port")
    polls = [e.ns for e in groups[0] if e.name == "queued" and e.slot == -1]
    results = []
    for index, client in enumerate(clients):
        own = groups[client["port"]]
        if not any(e.name == "retire" for e in own):
            continue
        accepted = timeline.connection(own, CAPACITY)
        if sum(e.name == "candidate" for e in own) > 1:
            # The ordinal join below requires a unique selection. The report
            # still counts all claims and fails on any unmatched retirement.
            continue
        mark, poll, candidate, cas = timeline.decision(own, polls)
        # Count completed server writes at the selected mark, not at the
        # later CAS log entry. The worker can resume before that log entry.
        number = sum(e.name == "replied" and e.ns <= mark.ns for e in own)
        if number == len(client["replies"]):
            continue
        if not 1 <= number < len(client["replies"]):
            raise ValueError("invalid reply ordinal")
        try:
            if split:
                previous, current, anchors = split_pair(own, client, number, mark.ns)
            else:
                previous = timeline.exchange(own, client, number - 1)
                current = timeline.exchange(own, client, number)
                anchors = {}
        except IndexError as error:
            raise ValueError("missing exchange for survivor") from error
        cancelled = timeline.one(own, "cancelled")
        rechecks = [e for e in own if e.name == "recheck_read"]
        if rechecks:
            extra = timeline.one(rechecks, "recheck_read")
            read = timeline.one([e for e in own if e.ns == current["read"]], "read")
            if extra.value <= 0 or extra.value != read.value:
                raise ValueError("inconsistent recheck byte count")
        if any(e.name in ("shutdown", "read_cancel", "close", "release") and
               e.ns < current["replied"] for e in own):
            raise ValueError("retired socket already closed")
        timeline.ordered(waiter["start"], poll)
        worker = dict(index=index, number=number, port=accepted.port, slot=accepted.slot,
                      stamp=mark.value, observed=cas.extra, mark=mark.ns, scan=candidate.extra,
                      poll=poll, candidate=candidate.ns, decision_ns=cas.ns, cancelled=cancelled.ns,
                      replied=previous["replied"], received=previous["received"], follow=current["send"],
                      read=current["read"], resume=current["resume"], respond=current["respond"],
                      verified=current["received"], recheck=bool(rechecks),
                      recheck_read=rechecks[0].ns if rechecks else None, **anchors)
        check(worker, split)
        results.append(worker)
    return results
