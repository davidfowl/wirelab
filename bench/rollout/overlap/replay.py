"""Reconcile the client, supervisor and handler clocks before comparing policies."""
import argparse
import json
from pathlib import Path
import re
from statistics import median

from .run import CONTROLS, MODES, QUEUES, order


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def positive(x):
    return type(x) is int and x > 0


def ordered(*values):
    require(all(positive(x) for x in values) and tuple(sorted(values)) == values, "unexpected clock order")


def validate(row, after_drain):
    direction, mode, count, _ = row["point"]
    a, b = direction
    warm = mode == "warm" or mode in CONTROLS
    t = row["times"]
    # Supervisor stamps are recorded sequentially. The handlers need not
    # dispatch or finish in the order the clients entered the TCP queue.
    prefix = "grant intent spawn ready warm sample sampled" if warm else "grant intent spawn ready sample sampled"
    if mode == "serial":
        history = "grant intent sample sampled stop cancelled queue queued release "
        history += ("drained spawn ready permit answered exit" if after_drain else
                    "exit spawn ready permit answered")
    elif mode == "reject":
        history = prefix + " rejected queue queued answered release stop cancelled exit"
    else:
        history = prefix + " stop cancelled queue queued "
        history += {"dependent": "permit answered release exit", "expire": "eof exit permit answered",
                    "staged": "release permit answered exit", "warm": "release permit answered exit"}[mode]
    require(set(t) == set(history.split()), "wrong supervisor events")
    ordered(*(t[k] for k in history.split()))
    if mode == "expire":
        # The timer starts inside stop. Retain the existing 4 ms allowance.
        require(t["eof"] - t["stop"] >= 4_996_000_000, "early EOF during grace")

    require(positive(row["client"]) and set(row["processes"]) == {"o", "n"}, "missing process")
    for cost in row["processes"].values():
        require(set(cost) == {"cpu", "allocated", "rss"} and all(map(positive, cost.values())), "invalid cost")
    left, right = row["rss"]
    require(positive(left) and (right is None if mode == "serial" else positive(right)), "invalid resident sample")

    requests = {}
    for i, due, send, handler, reply, owner in row["requests"]:
        require(type(i) is int and i not in requests, "repeated request")
        ordered(due, send)
        if i == 2 and mode == "expire":
            require((handler, reply, owner) == (None, None, None), "expired upload counted as complete")
        else:
            ordered(send, handler, reply)
            expected = b if i == 0 or (i >= 5 and mode != "reject") else a
            require(owner == expected, "wrong generation")
        requests[i] = (due, send, handler, reply)
    require(set(requests) == set(range(0 if warm else 1, 5 + count)), "missing or extra request")

    ordered(requests[1][3], requests[2][0], requests[2][1], t["grant"])
    require(requests[3][0] == t["intent"], "wrong progress schedule")
    ordered(requests[3][3], requests[4][0], requests[4][3], t["sample"])
    if mode != "serial":
        ordered(t["spawn"], requests[3][1], requests[3][3], t["ready"], requests[4][0])
    if warm:
        ordered(t["ready"], requests[0][0], requests[0][1], requests[4][0],
                requests[4][3], requests[0][3], t["warm"])
    for i in range(5, 5 + count):
        due, send, handler, reply = requests[i]
        require(due == t["queue"], "wrong burst schedule")
        ordered(send, t["queued"], reply, t["answered"])
        if mode != "reject":
            ordered(t["permit"], handler)
        if i > 5:
            ordered(requests[i - 1][1], send)
            ordered(requests[i - 1][3], reply)
    if mode != "expire":
        ordered(t["release"], requests[2][2], requests[2][3], t.get("drained", t["exit"]))
    if mode == "serial":
        ordered(requests[2][3], t["spawn"])
    if mode == "reject":
        # The handler may already have run when the host acknowledges stop.
        # The supervisor reads this reply only after that acknowledgement.
        ordered(t["cancelled"], requests[2][3])
    if mode in ("staged", "warm"):
        ordered(t["answered"], requests[2][3])
    due, send, handler, reply = requests[5]
    return dict(schedule=send - due, wait=reply - send, total=reply - t["intent"],
                dispatch=handler - send, observed=reply - handler, all_clients=t["answered"] - due,
                last=max(requests[i][2] for i in range(5, 5 + count)) - due,
                old_progress=requests[3][3] - t["intent"], client=row["client"],
                rss=left + (right or 0), **{k: sum(proc[k] for proc in row["processes"].values())
                                           for k in ("cpu", "allocated")})


def check(rows, after_drain):
    seen = set()
    samples = []
    for row, point in zip(rows, order(), strict=True):
        require(tuple(row["point"]) == point and all(type(x) is type(y) for x, y in zip(row["point"], point)),
                "wrong group")
        metrics = validate(row, after_drain)
        for _, _, send, handler, reply, _ in row["requests"]:
            stamp = send, handler, reply
            require(stamp not in seen, "duplicate measurement")
            seen.add(stamp)
        samples.append((point, metrics))
    return samples


def read(file):
    with file.open() as stream:
        builds = json.loads(next(stream))
        require(set(builds) == {"o", "n"} and all(len(pair) == 2 for pair in builds.values())
                and len({x for pair in builds.values() for x in pair if re.fullmatch("[0-9a-f]{64}", x)}) == 4,
                "invalid build identities")
        return builds, list(map(json.loads, stream))


def report(samples):
    print("queue policy | median ms unless marked | first-client p95 is the maximum of 12")
    for count in QUEUES:
        for mode in MODES:
            group = [m for (_, arm, n, _), m in samples if arm == mode and n == count]
            values = {k: round(median(s[k] for s in group) / 1e6, 3) for k in group[0]
                      if k not in ("allocated", "rss")}
            values.update(p95=max(s["wait"] for s in group) / 1e6,
                          rssMiB=median(s["rss"] for s in group) / 1024,
                          allocatedKiB=median(s["allocated"] for s in group) / 1024)
            print(count, mode, " ".join(f"{k}={v:.3f}" for k, v in values.items()))
        matched = {(way, idx, arm): m for (way, arm, n, idx), m in samples if n == count and arm in MODES}
        for key in ("wait", "total", "last"):
            print(count, key, "warm lower than staged", sum(
                m[key] < matched[way, idx, "staged"][key]
                for (way, idx, arm), m in matched.items() if arm == "warm"), "/ 12")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--after-drain", action="store_true")
    args = parser.parse_args()
    builds, rows = read(args.archive)
    samples = check(rows, args.after_drain)
    for (_, mode, _, _), metrics in samples:
        if mode in CONTROLS:
            print(mode, "wait ms", round(metrics["wait"] / 1e6, 3))
    report(samples)
