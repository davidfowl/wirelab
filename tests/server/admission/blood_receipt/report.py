"""Join the previous verified reply to a Blood recheck on the same connection."""
import argparse
from collections import Counter
from pathlib import Path

from ..blood_busy import report as busy
from ..blood_timing.replay import INPUT, events, require
from ..receipt_order import report as order
from ..receive_stamps import report as receipt
from ..receive_stamps.stamps import bounds
from .run import schedule

HERE = Path(__file__).parent
ARCHIVE = HERE / "runs.jsonl.gz"


def check_holds(trace):
    holds = trace["read_holds"]
    ms = trace["read_hold_ms"]
    expected = {str(c["port"]) for c in trace["clients"]} if ms else set()
    require(set(holds) == expected, "wrong delayed readers")
    if ms:
        for client in trace["clients"]:
            before, after = holds[str(client["port"])]
            busy.ordered(client["sent"][0], before, before + ms * busy.MS,
                         after, client["replies"][1])


def recheck(own, previous):
    # The probe brackets the last nonblocking receive. The worker can read a
    # new request after selection. Only a terminal empty recheck qualifies.
    if not any(e.name == "retire" for e in own):
        return None
    inputs = [e.ns for e in own if e.name in INPUT]
    if len(inputs) != previous["number"] + 1:
        return None
    idle, selected, retired, leave = own[-4:]
    require([e.name for e in own[-4:]] == ["idle", "selected", "retire", "leave"],
            "unexpected retirement sequence")
    busy.ordered(previous["start"], inputs[-1], idle.ns, selected.ns, retired.ns, leave.ns)
    times = (previous["lo"], previous["hi"], previous["verified"],
             previous["next"], selected.ns, retired.ns)
    return order.classify(*times), times


def analyze(trace, row):
    check_holds(trace)
    intervals = list(receipt.intervals(trace))
    counts = Counter(p["kind"] for p in intervals if "next" in p)
    row.update(long_pause=counts["pause"], long_with_verification=counts["before_verification"],
               ambiguous=counts["ambiguous"], short=counts["short"],
               width_ns=max(p["hi"] - p["lo"] for p in intervals))
    peers = events(trace["events"]) if trace["logged"] else {}
    if peers:
        starts = {port: [e.ns for e in own if e.name in INPUT] for port, own in peers.items()}
        for p in intervals:
            require(starts[p["port"]][p["number"]] <= p["hi"], "stamp before worker input")
        waiter = trace["waiter"]
        if "received" in waiter:
            [packet] = trace["packets"][str(waiter["port"])]
            _, hi = bounds(trace["before"], trace["after"], packet,
                           waiter["connected"], waiter["received"])
            [read] = starts[waiter["port"]]
            require(read <= hi, "stamp before waiter input")

    samples, orders, labels = [], [], []
    for p in intervals:
        client = trace["clients"][p["index"]]
        if client.get("failure", {}).get("number") != p["number"] + 1:
            continue
        samples.append(p)
        # No comparable idle interval if a split prefix already began the
        # next request. Never borrow worker timestamps from another build.
        observed = recheck(peers[p["port"]], p) if peers and not trace["split"] else None
        if observed:
            orders.append(observed)
        label = observed[0] if observed else "unknown"
        # Linux can associate a later TCP segment's stamp with this read.
        if label == "before receipt":
            label = "before stamp"
        labels.append(f'{p["index"]}/{p["number"] + 1} {label}')
    require(len(samples) == row["failed"], "missing previous reply")
    row["loss_order"] = " | ".join(labels)
    return samples, orders


def replay(path, *, prove=False):
    rows, samples, orders = [], [], []
    for trace, row in busy.launches(path, schedule):
        gaps, windows = analyze(trace, row)
        rows.append(row)
        samples.extend(gaps)
        orders.extend(windows)
    if prove:
        receipt.prove(samples)
        order.prove(orders)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, nargs="?", default=ARCHIVE)
    parser.add_argument("--prove", action="store_true")
    parser.add_argument("--require-progress", action="store_true")
    args = parser.parse_args()
    rows = replay(args.archive, prove=args.prove)
    table = busy.render(rows)
    print(table, end="")
    if args.archive == ARCHIVE:
        require(table == (HERE / "summary.csv").read_text(), "stale summary")
    if args.require_progress and any(r["repeat"] and (r["failed"] or r["waiter_error"]) for r in rows):
        raise SystemExit("Busy workload lost requests")
