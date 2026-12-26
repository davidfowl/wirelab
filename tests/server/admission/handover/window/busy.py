"""Keep the eight original busy clients separate from the queued GET."""
import os

from tests.library import busy_progress, idle_slots
from ..clock.replay import require

SLOTS = idle_slots.SLOTS["blood"]
TARGET = SLOTS * (idle_slots.BUSY_ROUNDS + 1)
MS = 1_000_000


def workers(log):
    # The server still owns the shared file offset. Ignore an unfinished line.
    fd = log.fileno()
    data = os.pread(fd, os.fstat(fd).st_size, 0).rpartition(b"\n")[0]
    active, peers = {}, {}
    for line in data.decode().splitlines():
        stamp, slot, event, value = line.split()
        stamp, slot, value = int(stamp), int(slot), int(value)
        if event == "accept":
            require(slot not in active and value not in peers, "ambiguous worker ownership")
            active[slot] = peers[value] = dict(slot=slot, accept=stamp, admits=[])
        require(slot in active, "missing worker accept")
        if event == "admit":
            active[slot]["admits"].append(stamp)
        elif event in ("probe", "retire", "leave"):
            active[slot][event] = stamp
        if event == "leave":
            del active[slot]
    return peers


def socket_at(client, number):
    port = client["port"]
    for after, replacement in client.get("reconnected", []):
        if after < number:
            port = replacement
    return port


def join(log, trace, row):
    peers = workers(log)
    waiter = trace["waiter"]
    start = waiter["start"]
    owners = {p for p, w in peers.items() if w["accept"] <= start < w.get("leave", start + 1)}
    row["pressure_slots"] = len(owners)
    for loss in row["losses"]:
        client = trace["clients"][loss["index"]]
        worker = peers.get(socket_at(client, loss["number"]), {})
        loss.update({event + "_ns": worker[event] for event in ("probe", "retire", "leave") if event in worker})
        if "retire" in worker:
            loss["retired_before_attempt"] = worker["retire"] < loss["send_ns"]

    require(owners == {c["port"] for c in trace["clients"]}, "missing incumbent at waiter start")
    waiting = peers.get(waiter.get("port"))
    require(waiting and waiting["accept"] >= start, "missing waiter accept")
    row["waiter_accept_ms"] = (waiting["accept"] - start) / MS
    if "received" in waiter:
        require(len(waiting["admits"]) == 1 and
                waiter["start"] <= waiting["admits"][0] <= waiter["received"], "wrong waiter admission")
    for client in trace["clients"]:
        for number, reply in enumerate(client["replies"]):
            worker = peers.get(socket_at(client, number))
            require(worker and any(client["sends"][number] <= t <= reply for t in worker["admits"]),
                    "missing incumbent admission")


def exercise(port, log, row, split):
    trace = dict(split=split, clients=[], waiter={})
    problem = None
    try:
        idle_slots.busy(port, SLOTS, trace=trace, split=split)
    except (AssertionError, OSError) as error:
        problem = type(error).__name__

    clients, waiter = trace["clients"], trace["waiter"]
    counts = [len(c["replies"]) for c in clients]
    losses = []
    for i, client in enumerate(clients):
        if "failure" in client:
            failure = client["failure"]
            losses.append(dict(index=i, number=failure["number"], send_ns=client["sends"][-1],
                               failed_ns=failure["failed"], eof=failure["error"] == "AssertionError(b'')"))
    row.update(per_client=counts, replies=sum(counts), failed=len(losses), losses=losses,
               unattempted=TARGET - sum(counts) - len(losses), waiter_ms=None,
               reconnects=sum(len(c.get("reconnected", [])) for c in clients))
    require("start" in waiter, "busy setup incomplete")
    if "received" not in waiter:
        waiter["error"] = "missing waiter reply"
    summary, _ = busy_progress.summarize(trace, slots=SLOTS)
    row.update(waiter_ms=summary["waiter_ms"], late_sends=summary["pauses_at_least_100ms"],
               pause_max_ms=(summary["pause_ms"] or {}).get("100"),
               sleep_late_p99_ms=(summary["sleep_overshoot_ms"] or {}).get("99"),
               reply_p99_ms=(summary["reply_ms"] or {}).get("99"))
    row["overlap"] = sum(c["replies"][0] <= waiter["start"] <
                         (c["failure"]["failed"] if "failure" in c else c["sleep"][-1][1])
                         for c in clients)
    if log is not None:
        join(log, trace, row)
    require(not problem and row["replies"] == TARGET and row["waiter_ms"] is not None
            and row["overlap"] == SLOTS, "busy workload incomplete")
