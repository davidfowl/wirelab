"""Check per-socket chronology before attributing any reuse outcome."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path

from ..report import check
from .capture import CASES, DIRECT

NS = 1_000_000
SUCCESS = {"reply", "announced"}


def pending_stage(item):
    for key, stage in (("due", "connect"), ("write", "travel"), ("queued", "write"),
                       ("drained", "drain")):
        if key not in item:
            return stage
    return "reply"


def classify(item, decision):
    # Timeline.lean. A local write can finish before the server sees any bytes.
    if decision is None:
        return "no recorded eviction"
    if decision < item["due"]:
        return "before due"
    if decision < item["write"]:
        return "during dispatch lag"
    return "delivery order unknown"


def chronology(item):
    keys = ("begin", "due", "write", "queued", "drained")
    present = [k for k in keys if k in item]
    if not present or tuple(present) != keys[:len(present)]:
        raise ValueError("incomplete send chronology")
    result = item["result"]
    if result not in SUCCESS | {"empty", "partial", "pending", "refused"}:
        raise ValueError("unknown result")
    if result in SUCCESS and len(present) != len(keys):
        raise ValueError("success without completed send")
    if result in ("pending", "refused"):
        if "observed" in item:
            raise ValueError("pending or refused with a response")
    else:
        if "write" not in item:
            raise ValueError("response without attempted write")
        present.append("observed")
    # An unissued write can still be scheduled in the future at cutoff.
    if "due" in present and "write" not in present:
        present.remove("due")
    stamps = [item[k] for k in [*present, "end"]]
    if stamps != sorted(stamps) or stamps[0] < 0:
        raise ValueError("client clock order")


def replay(row):
    events = defaultdict(lambda: defaultdict(list))
    last = 0
    for kind, peer, stamp in row["events"]:
        if stamp < last:
            raise ValueError("unsorted native events")
        last = stamp
        if kind not in ("accept", "held", "request", "handover", "evict") or peer <= 0:
            raise ValueError("unknown event")
        events[peer][kind].append(stamp)
    for ev in events.values():
        if len(ev["accept"]) != 1:
            raise ValueError("native events require one accept")
        if any(t < ev["accept"][0] for stamps in ev.values() for t in stamps):
            raise ValueError("event before accept")
        if ev["held"] and ev["request"] and ev["held"][0] > ev["request"][0]:
            raise ValueError("held after dispatch")
        if ev["evict"] and (ev["handover"] or any(t >= ev["evict"][0] for t in ev["request"])):
            raise ValueError("inconsistent retirement")
    if len(row["attempts"]) != row["clients"]:
        raise ValueError("missing client")
    counts, stages = Counter(), Counter()
    done, first, misses = [], [], []
    used = set()
    ordinal = Counter()
    late = 0
    for client in row["attempts"]:
        previous = None
        done.append(0)
        first.append(None)
        for item in client:
            chronology(item)
            result, peer, phase = item["result"], item["peer"], item["phase"]
            if previous and previous["end"] > item["begin"]:
                raise ValueError("overlapping client attempts")
            if phase == "fresh":
                if previous and previous["result"] == "reply":
                    counts["noticed"] += 1
                if peer is not None:
                    if peer in used:
                        raise ValueError("repeated peer")
                    used.add(peer)
                    # A connect can wait in the backlog without an accept.
                    accepts = events[peer]["accept"]
                    if len(accepts) > 1 or (accepts and accepts[0] < item["begin"]):
                        raise ValueError("incorrect accept")
                elif "due" in item or result not in ("refused", "pending"):
                    raise ValueError("missing peer")
            elif phase != "reuse" or not previous or previous["result"] != "reply" or previous["peer"] != peer:
                raise ValueError("reuse without same persistent peer")
            if previous and previous["result"] == "pending":
                raise ValueError("attempt after cutoff")
            previous = item
            counts[phase] += 1
            counts["refused" if result == "refused" else phase + "_" + result] += 1
            if result == "pending":
                stages[pending_stage(item)] += 1
            if result in SUCCESS:
                done[-1] += 1
                if first[-1] is None:
                    first[-1] = round(item["end"]/NS, 2)
            if peer is None:
                continue
            ordinal[peer] += 1
            # Native hello uses MAX_REQUESTS from src/rattle/src/phase.rs.
            if ordinal[peer] > 100 or (ordinal[peer] == 100 and result == "reply"):
                raise ValueError("reuse beyond native limit")
            ev = events[peer]
            reads = ev["request"]
            observed = item.get("observed", item["end"])
            if result in SUCCESS and (not reads or reads[0] > observed):
                raise ValueError("missing worker receipt")
            # Even after the observation cutoff, closing other sockets can
            # make room for this GET. Count that dispatch without inventing
            # a successful client reply. Each peer is strictly sequential.
            if reads and (reads[0] <= observed or result == "pending"):
                if "write" not in item or reads[0] < item["write"]:
                    raise ValueError("worker before write")
                dispatch = reads.pop(0)
                if dispatch > observed:
                    late += 1
                if ev["handover"] and (ev["handover"][0] <= observed or result == "pending"):
                    if ev["handover"].pop(0) < dispatch or result == "reply":
                        raise ValueError("wrong handover")
                elif result == "announced" and ordinal[peer] < 100:
                    raise ValueError("missing handover")
            if phase == "reuse" and result == "empty":
                decision = next(iter(ev["evict"]), None)
                misses.append(classify(item, decision))
    if set(events) != used:
        raise ValueError("unmatched event")
    for ev in events.values():
        if ev["request"] or ev["handover"] or len(ev["evict"]) > 1 or len(ev["held"]) > 1:
            raise ValueError("extra worker event")
    if "summary" in row:
        summary = row["summary"]
        check(dict(summary, clients=row["clients"]))
        if done != list(summary["completed"]):
            raise ValueError("per-client counts disagree")
        for a, b in zip(first, summary["first_ms"]):
            if a != b and (a is None or b is None or abs(a-b) > 1):
                raise ValueError("first success disagrees")
        reported = Counter(summary["counts"])
        if reported != counts:
            raise ValueError("attempt counts disagree")
    return dict(ok=sum(done), reuse=counts["reuse"], attempts=sum(map(len, row["attempts"])), peers=len(used),
                zero=done.count(0), worst=max((v for v in first if v is not None), default=None),
                pending=dict(stages), after_cutoff=late, misses=misses)


def control(row, result):
    clients = row["attempts"]
    mode = row["mode"]
    if [len(c) for c in clients] != [1 if mode == "cutoff" else 2] + [1]*8:
        raise ValueError("wrong control shape")
    if any(c[0]["result"] != "reply" for c in clients[:8]):
        raise ValueError("expected eight persistent clients")
    waiter = clients[-1][0]
    if not any(k == "held" and p == waiter["peer"] for k, p, _ in row["events"]):
        raise ValueError("waiter did not encounter a full listener")
    if mode == "cutoff":
        if waiter["result"] != "pending" or result["pending"] != {"reply": 1}:
            raise ValueError("expected a pending reply")
        return
    reuse = clients[0][1]
    if waiter["result"] not in SUCCESS or reuse["phase"] != "reuse":
        raise ValueError("missing waiter reply or oldest reuse")
    if mode == "prompt" and reuse["result"] not in SUCCESS:
        raise ValueError("prompt reuse failed")
    if mode == "late" and result["misses"] != ["during dispatch lag"]:
        raise ValueError("delayed reuse did not straddle eviction")


def read(lines, rounds, cases=CASES):
    rows = {}
    for line in lines:
        row = json.loads(line)
        key = row["seed"], row["mode"], row["clients"]
        if key in rows or ("summary" in row) != (row["mode"] in ("mixed", "direct")):
            raise ValueError("duplicate trial or missing/unexpected summary")
        rows[key] = row
    expected = {(seed, mode, n) for seed in range(1, rounds+1) for mode, n in cases}
    if not rows or set(rows) != expected:
        raise ValueError("incomplete trace comparison")
    for key, row in rows.items():
        result = replay(row)
        if "summary" not in row:
            control(row, result)
        yield key, result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--no-app-delay", action="store_true", help="expect only direct workloads")
    args = parser.parse_args()
    with gzip.open(args.input, "rt") as data:
        for key, result in read(data, args.rounds, DIRECT if args.no_app_delay else CASES):
            print(*key, result)
