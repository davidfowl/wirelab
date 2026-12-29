"""Check each first reply and separate pre-accept time from worker and client delay."""
from collections import Counter
from gzip import open as unpack
import json
from pathlib import Path
import subprocess
import sys

from tests.library import idle_slots
from tests.library.busy_progress import summarize
from tests.server.admission.receive_stamps import report
from ...clock.replay import client_history, ordered, require
from ...run import percentile
from ..busy import SLOTS, TARGET, MS
from ..watch.batch.qualification.parked.trace.replay import repeated
from ..watch.replay import check_cost
from .capture import schedule

HERE = Path(__file__).parent


def listeners(row):
    active, accepted = {}, {}
    previous = 1
    for kind, place, stamp, *values in row["events"]:
        require(row["name"] == "trace" and 0 <= place < row["slots"], "wrong listener")
        if kind == "A":
            port, took = values
            ordered([previous, took, stamp])
            previous = stamp
            require(0 < port < 65536 and port not in accepted, "ambiguous source port")
            if place in active:
                prior = accepted[active[place]]
                if len(prior) == 4:
                    ordered([prior[-1], took])
            active[place] = port
            accepted[port] = [place, took, stamp]
        else:
            require(kind == "W" and place in active, "unknown visit")
            [visit] = values
            first = accepted[active[place]]
            require(stamp == first[2] and len(first) == 3, "ambiguous visit")
            ordered([stamp, visit])
            first.append(visit)
    if row["name"] == "trace":
        require(accepted and next(iter(accepted.values()))[2] < row["begin"], "missing startup")
        require(all(x[2] >= row["begin"] for x in list(accepted.values())[1:]), "unexpected startup")
    return accepted


def split_budget(trace):
    """Eight protected slots. Keep the original clock even if every suffix was late."""
    require(trace["split"], "expected split requests")
    summary, failures = summarize(trace, slots=SLOTS)
    require(not failures and summary["replies"] == TARGET and summary["waiter_ms"] is not None,
            "incomplete split run")
    owners, waiter = trace["clients"], trace["waiter"]
    start = waiter["start"]
    for owner in owners:
        require(owner["replies"][0] <= start < owner["sends"][-1], "expected full overlap")
        require(all(i == len(owner["sends"]) - 1 for i, _ in owner.get("reconnected", [])),
                "owner changed before last suffix")

    # Hold the first follow-up and actual sleep durations fixed. Give all
    # exchanges zero cost. The fastest projected owner can be a different one.
    def asleep(owner):
        return sum(end - begin for begin, end in owner["sleep"][:-1])

    projected = min(c["sends"][1] + asleep(c) for c in owners)
    first = min(owners, key=lambda c: c["sends"][-1])
    final = first["sends"][-1]
    require(projected <= final <= waiter["received"], "invalid eight-slot order")
    exchanges = sum(end - begin for begin, end in zip(first["sends"][1:-1], first["replies"][1:-1], strict=True))
    return dict(sleep_only=projected - start, first_suffix=final - start,
                exchanges=exchanges, after_suffix=waiter["received"] - final,
                margin=start + int(idle_slots.LIMIT * 1_000_000_000) - final)


def receipt_budget(trace):
    """Hold delays after kernel receipt fixed and remove all time before it."""
    budget = split_budget(trace)
    owners = trace["clients"]
    # The stamped reader opens an unused socket after a closing final reply.
    # Only those empty replacements can be removed from the original roster.
    packets = {str(port): times for port, times in trace["packets"].items()}
    require(len(packets) == len(trace["packets"]), "ambiguous local port")
    for owner in owners:
        for _, port in owner.get("reconnected", []):
            require(packets.pop(str(port), None) == [], "unexpected replacement traffic")
    rows = [[] for _ in owners]
    for r in report.intervals(dict(trace, packets=packets)):
        # Exclude the initial GET and the final suffix itself.
        if r["number"] and "next" in r:
            rows[r["index"]].append(r)

    # Each send-to-receipt duration is at most hi - start. Subtract
    # that upper bound for each owner before finding the earliest.
    final = [c["sends"][-1] - trace["waiter"]["start"] for c in owners]
    totals = [sum(r["hi"] - r["start"] for r in group) for group in rows]
    projected = min(t - cost for t, cost in zip(final, totals, strict=True))
    first = final.index(min(final))
    samples = rows[first]
    width = sum(r["hi"] - r["lo"] for r in samples)
    to_stamp = totals[first]
    after = budget["exchanges"] - to_stamp
    require(budget["sleep_only"] <= projected <= budget["first_suffix"], "invalid projection")
    return dict(budget, instant_receipt_floor=projected,
                send_to_stamp=(to_stamp - width, to_stamp),
                stamp_to_verified=(after, after + width)), samples


def final_reply(owner):
    # Older captures have only the end of the iteration. That upper bound
    # can leave the order inconclusive when a replacement connects quickly.
    if "verified" not in owner:
        return owner["replies"][-1]
    require(len(owner["verified"]) == len(owner["sends"]) - 1, "missing verified reply")
    stamp = owner["verified"][-1]
    ordered([owner["sends"][-1], stamp, owner["replies"][-1]])
    return stamp


def split(row, accepted):
    trace = row["trace"]
    require(trace["split"], "missing split")
    summary, failures = summarize(trace, slots=SLOTS)
    require(not failures and not row["error"] and summary["replies"] == row["replies"] == TARGET,
            "split did not complete")
    require(summary["waiter_ms"] == row["waiter_ms"] and row["overlap"] == SLOTS, "wrong waiter summary")
    owners, waiter = trace["clients"], trace["waiter"]
    start, port = waiter["start"], waiter["port"]
    final = {}
    for owner in owners:
        require(owner["replies"][0] <= start < owner["sleep"][-1][-1], "missing overlap")
        # An announced close on the final reply may open an unused
        # replacement. Never treat that connection as an incumbent.
        for index, _ in owner.get("reconnected", []):
            require(index == len(owner["sends"]) - 1, "owner changed before last suffix")
        if accepted:
            require(len(accepted[owner["port"]]) == 4, "missing owner visit")
            seat, _, _, worker = accepted[owner["port"]]
            require(seat not in final and worker <= owner["replies"][0], "incumbent identity")
            final[seat] = owner["sends"][-1]
    if accepted:
        clients = {owner["port"] for owner in owners} | {port}
        extras = {new for owner in owners for _, new in owner.get("reconnected", [])}
        measured = set(list(accepted)[1:])
        require(clients <= measured <= clients | extras, "unknown or missing socket")
        require(len(accepted[port]) == 4, "missing waiter visit")
        place, took, _, _ = accepted[port]
        require(all(accepted[new][2] >= final_reply(owner)
                    for owner in owners for _, new in owner.get("reconnected", []) if new in accepted),
                "replacement before final reply")
        if row["slots"] == SLOTS:
            require(set(final) == set(range(SLOTS)) and final[place] <= took, "reused occupied place")
        else:
            require(place not in final, "capacity control missed spare")
    floor = min(c["sends"][-1] for c in owners) - start
    return [(port, start, waiter["sent"], waiter["received"])], floor


def fixed(row, accepted):
    if accepted:
        repeated(row, {k: v[2] for k, v in accepted.items()}, {})
        require(all(len(accepted[p]) == 4 for p, _ in row["clients"]), "missing first worker")
    check_cost(row)
    first, counts, used = [], Counter(), set()
    for port, events in row["clients"]:
        require(port not in used, "duplicate client")
        used.add(port)
        last = events[-1][0]
        if last == "lost" and sum(e[0] == "send" for e in events) == 1:
            last = "lost_new"
        require(last in ("announced", "reply", "lost", "lost_new", "noticed"), "unfinished exchange")
        client_history(dict(client=events, outcome=last))
        counts[last] += 1
        counts["completed"] += sum(e[0] in ("reply", "announced") for e in events)
        if last != "lost_new":
            require(events[2][0] == "queued" and events[3][0] in ("reply", "announced"), "first reply")
            first.append((port, events[0][1], events[2][1], events[3][1]))
    for field in ("announced", "lost", "lost_new", "noticed"):
        require(counts[field] == row[field], "incorrect close count")
    require(counts["completed"] == sum(row["done"]), "missing reply")
    latency = [(end-start)/MS for _, start, _, end in first]
    require(counts["reply"] + row["last_announced"] == len(row["done"]), "wrong terminal reply")
    summary = row["admission"]
    require(len(latency) == summary["count"] and abs(max(latency)-summary["max_ms"]) < .00001
            and abs(percentile(latency, .99)-summary["p99_ms"]) < .011, "admission summary")
    return first, None


def charge(times):
    start, queued, took, accepted, worker, end = times
    ordered([start, queued, end])
    ordered([start, accepted, worker, end])
    ordered([took, accepted])
    return max(0, took - queued), accepted - start, worker - accepted, end - worker


def compare(samples):
    command = ["lean", "-DwarningAsError=true", "--run", HERE/"First.lean"]
    args = [",".join(map(str, times)) for times in samples]
    answers = subprocess.check_output([*command, *args], text=True).splitlines()
    require([tuple(map(int, line.split())) for line in answers] == list(map(charge, samples)),
            "Lean disagrees")


def audit(row):
    require(row["passed"] is (row["error"] is None), "incorrect verdict")
    accepted = listeners(row)
    first, floor = (split if row["case"] == "split" else fixed)(row, accepted)
    samples = []
    for port, start, queued, end in first:
        ordered([row["begin"], start, queued, end, row["begin"]+row["elapsed_ns"]])
        if accepted:
            _, took, stamp, worker = accepted[port]
            times = start, queued, took, stamp, worker, end
            charge(times)
            samples.append(times)
    total = [end - start for _, start, _, end in first]
    return total, samples, floor


def returns(row):
    # A successful accept in the same place bounds the PREVIOUS
    # occupant's departure from above. It cannot date the final poll.
    active, next_use = {}, {}
    for kind, place, stamp, *values in row["events"]:
        if kind == "A":
            port, _ = values
            if place in active:
                next_use[active[place]] = stamp
            active[place] = port
    attempts = []
    for port, events in row["clients"]:
        ending = events[-1][0]
        if ending not in ("lost", "noticed") or len(events) <= 4:
            continue
        # A noticed EOF precluded an attempt. A send that throws has
        # no queued stamp. Neither should be assigned zero write cost.
        i = -2 if ending == "noticed" else -4 if events[-2][0] == "queued" else -3
        (sleep, base, delay), (wake, actual) = events[i-1:i+1]
        require((sleep, wake) == ("sleep", "wake"), "missing sleep")
        target = base + delay
        stamp = next_use.get(port)
        status = ("before target" if stamp and stamp < target else
                  "before wake" if stamp and stamp < actual else "unknown at wake")
        send = None if ending == "noticed" else events[i+1][1]
        queued = events[-2][1] if events[-2][0] == "queued" else None
        attempts.append((ending, status, actual - target,
                         None if send is None else send - actual,
                         None if queued is None else queued - send))
    require(len(attempts) == row["lost"] + row["noticed"], "missing return")
    return attempts


def late_visit(row):
    # Client send *starts* can be well after the socket is accepted.
    accepted = listeners(row)
    spans = []
    for port, events in row["clients"]:
        _, _, stamp, worker = accepted[port]
        send = events[1][1]
        spans.append((worker - stamp, send - stamp, worker - send))
    return max(spans)


def review(path, reverse, cost_only=False):
    hashes, samples, failures = {}, [], []
    with unpack(path, "rt") as file:
        for row, point in zip(map(json.loads, file), schedule(reverse, cost_only), strict=True):
            require((row["case"], row["slots"], row["name"]) == point, "wrong trial order")
            digest = row["sha256"]
            require(len(bytes.fromhex(digest)) == 32 and hashes.setdefault(row["name"], digest) == digest,
                    "changed executable")
            total, fresh, floor = audit(row)
            samples.extend(fresh)
            print(*point, len(total), ">=1s", sum(t >= 1000*MS for t in total), "max ms", round(max(total)/MS, 3),
                  "first final suffix ms", None if floor is None else round(floor/MS, 3),
                  "server/client ms", round(row["server_ns"]/MS, 2), round(row["client_ns"]/MS, 2))
            if floor is not None and row["slots"] == SLOTS:
                print("  split timing (ns)", split_budget(row["trace"]))
            if fresh:
                worst = fresh[total.index(max(total))]
                print("  worst lower / accept / worker / receive ms", *(round(t/MS, 3) for t in charge(worst)),
                      "max worker ms", round(max(charge(t)[2] for t in fresh)/MS, 3))
            if row["case"] == "cost":
                if fresh:
                    print("  max visit / send after accept / visit after send ms",
                          *(round(t/MS, 3) for t in late_visit(row)))
                for end, how, *clocks in returns(row):
                    print(" ", end, how, "wake lateness / before send / write call ms",
                          *(None if t is None else round(t/MS, 3) for t in clocks))
            if not row["passed"]:
                failures.append((point, row["error"]))
    require(len(set(hashes.values())) == 2, "missing comparison")
    compare(samples)
    print(len(samples), "native chains matched Lean", failures)
    return hashes, failures


if __name__ == "__main__":
    directory = Path(sys.argv[1]) if len(sys.argv) == 2 else HERE
    builds, failed = review(directory/"first.jsonl.gz", False)
    if (directory/"repeat.jsonl.gz").exists():
        repeat, errors = review(directory/"repeat.jsonl.gz", True)
        require(repeat == builds, "different binaries")
        failed.extend(errors)
    if (directory/"cost.jsonl.gz").exists():
        repeat, errors = review(directory/"cost.jsonl.gz", False, True)
        require(repeat == builds, "different repeat binaries")
        failed.extend(errors)
    sys.exit(int(bool(failed)))
