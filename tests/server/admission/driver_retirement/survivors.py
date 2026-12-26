"""Join successful retirement claims to verified replies on the original socket."""
from collections import defaultdict

from tests.library import busy_progress as progress, busy_timeline as timeline, idle_slots

CAPACITY = idle_slots.SLOTS["csharp"]


def check(worker):
    """Recheck compact timestamps. Port ownership and ordinal joins require the raw trace."""
    fields = ("index", "number", "slot", "port", "stamp", "observed", "scan", "mark", "poll",
              "candidate", "decision_ns", "cancelled", "replied", "received", "follow",
              "read", "resume", "respond", "verified")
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
    timeline.ordered(*(worker[k] for k in ("received", "follow", "read", "resume", "respond", "verified")))
    timeline.ordered(worker["mark"], worker["read"])
    timeline.ordered(worker["candidate"], worker["resume"])
    # The watcher logs cancellation after Cancel returns. A worker can
    # resume before that marker, even after a successful recheck.
    extra = worker.get("recheck_read")
    if worker.get("recheck") is not (extra is not None):
        raise ValueError("inconsistent recheck")
    if extra is not None:
        if type(extra) is not int:
            raise ValueError("invalid recheck timestamp")
        timeline.ordered(worker["decision_ns"], extra, worker["read"])
        timeline.ordered(worker["follow"], extra)


def collect(trace, rows):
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
        mark, poll, candidate, cas = timeline.decision(own, polls)
        # Count completed server writes at the selected mark, not at the
        # later CAS log entry. The worker can resume before that log entry.
        number = sum(e.name == "replied" and e.ns <= mark.ns for e in own)
        if number == len(client["replies"]):
            continue
        if not 1 <= number < len(client["replies"]):
            raise ValueError("invalid reply ordinal")
        try:
            previous = timeline.exchange(own, client, number - 1)
            current = timeline.exchange(own, client, number)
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
                      recheck_read=rechecks[0].ns if rechecks else None)
        check(worker)
        results.append(worker)
    return results
