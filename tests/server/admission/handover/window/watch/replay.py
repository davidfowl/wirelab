"""Audit every original deadline, even when the capture returned a failure."""
from collections import Counter
import json
from pathlib import Path
import sys

from ...clock.replay import ordered, require
from ..gap.identity import capture, cost
from ..gap.identity.replay import clients
from ..replay import audit
from .boundary import MS, thresholds
from .build import POLICIES
from .run import COUNT, passed, schedule

HERE = Path(__file__).parent


def read(path):
    with path.open() as stream:
        return list(map(json.loads, stream))


def check_cost(row):
    require(row["error"] == cost.verdict(row, count=COUNT), "incorrect cost verdict")
    for k in ("server_ns", "client_ns", "elapsed_ns", "before_kib", "after_kib", "peak_kib"):
        require(type(row[k]) is int and row[k] > 0, "missing cost")
    total = sum(row["done"])
    require(total == row["admission"]["count"] + row["reply"]["count"], "incorrect total")
    require(row["admission"]["count"] + row["lost_new"] == 16 + row["reconnects"],
            "missing connection")
    require(row["reconnects"] == row["announced"] - row["last_announced"]
            + row["lost"] + row["lost_new"] + row["noticed"], "reconnect accounting")
    for key in ("admission", "reply"):
        require(0 < row[key]["p99_ms"] <= row[key]["max_ms"], "invalid percentile")


def check_run(row, point, hashes):
    block, case, name = point
    require((row["block"], row["case"], row["policy"]) == point, "wrong launch order")
    digest = row["sha256"]
    require(len(bytes.fromhex(digest)) == 32 and hashes.setdefault(name, digest) == digest, "changed build")
    if case in ("return", "shift"):
        require(row["kind"] == "plain" and row["busy"] is False, "wrong listener")
        for w, pair in zip(row["waves"], capture.cases(block, case == "shift"), strict=True):
            require((w["delay_ms"], w.get("pause_ms", 0)) == pair, "changed schedule")
            clients(w)
    elif case in ("answered", "quiet"):
        ordered([row["oldest_ns"], row["start_ns"], row["received_ns"], row["end_ns"]])
        require(row["survivors"] == 7 and row["passed"] is True
                and 0 < row["received_ns"] - row["start_ns"] < 1000 * MS, "fresh admission")
    elif case == "cost":
        check_cost(row)
    else:
        require(row["kind"] == "plain" and
                row["load"] == ("apart" if case in ("busy", "split") else "shared"), "wrong placement")
        audit(row)


def diagnostic(row, decisions):
    clients(row)
    require(row["passed"], "diagnostic sockets")
    events = row["events"]
    ordered([row["starts"][0], *(event[2] for event in events), row["received_ns"]])
    for event, since, now, moved, selected in events:
        require(event in ("scan", "notice", "vacate") and type(selected) is int and selected in (0, 1),
                "unexpected watch event")
        decisions.append(((since, now, moved), selected))

    # Restrict the budget calculation to one stable idle interval after
    # the first handover. A different winner needs a separate argument.
    later = [e for e in events if e[2] >= row["start_ns"]]
    require(later and later[0][0] == "scan" and later[0][4] == 0, "missing veto")
    since = later[0][1]
    ordered([row["starts"][1], since, row["starts"][2], row["partial_ns"], row["start_ns"]])
    for _, stamp, now, moved, _ in later:
        require(stamp == since and row["partial_ns"] <= moved <= now - 100 * MS, "different interval")

    if row["delay_ms"]:
        require(all(e[0] == "scan" and e[4] == 0 for e in later), "unexpected retirement")
        return None

    require(len(later) >= 5 and all(e[0] == "scan" and e[4] == 0 for e in later[:-4]),
            "unexpected decision before notice")
    scan, notice, second, vacate = later[-4:]
    require(scan[0] == second[0] == "scan" and scan[4] == second[4] == 1
            and notice == ["notice", *scan[1:]] and vacate == ["vacate", *second[1:]],
            "missing notice or final recheck")
    ready = max(row["start_ns"], since + 600 * MS)
    first, last = scan[2], second[2]
    ordered([ready, first, first + 50 * MS, last, row["received_ns"]])
    # Instantiate Watch.budget. Only the excess over the nominal delays
    # and the final reply have to fit inside the remaining 250 ms.
    charge = max(0, first - ready - 100 * MS) + last - first - 50 * MS + row["received_ns"] - last
    require(charge < 250 * MS, "budget not established")
    return charge


def check_decisions(decisions):
    results = thresholds([triple for triple, _ in decisions])
    for (_, selected), answer in zip(decisions, results, strict=True):
        _, current, bounded, _ = answer.split()
        require(current == "true" and (bounded == "true") == bool(selected), "Lean disagrees with scan")


def review(directory):
    builds, decisions = {}, []
    trials = read(directory / "watch.jsonl")
    repeat = read(directory / "repeat.jsonl")
    for rows, points in ((trials, schedule()), (repeat, (p for p in schedule() if p[1] == "cost"))):
        for row, point in zip(rows, points, strict=True):
            check_run(row, point, builds)
    observed = read(directory / "events.jsonl")
    charges = []
    for row, delay in zip(observed, (0, 550, 550, 0), strict=True):
        require(row["delay_ms"] == delay, "wrong diagnostic order")
        require(builds.setdefault("trace", row["sha256"]) == row["sha256"], "changed probe")
        charge = diagnostic(row, decisions)
        if charge is not None:
            charges.append(charge)
    require(len(set(builds.values())) == 4, "expected four builds")
    check_decisions(decisions)
    print(len(decisions), "watch events checked against Lean. Budget charges (ns)", charges)
    return trials, repeat


def report(rows):
    for name in POLICIES:
        runs = [r for r in rows if r["policy"] == name]
        waves = [w for r in runs for w in r.get("waves", [])]
        returns = [w for w in waves if w["delay_ms"]]
        print(name, "returns", sum("reuse_reply_ns" in w for w in returns), "/", len(returns),
              "waiters under 1 s", sum(w["waiter_ok"] for w in waves), "/", len(waves))
        print("failed launches", dict(Counter(r["case"] for r in runs if not passed(r["case"], r))))
    for r in rows:
        if r["case"] == "cost":
            print(r["block"], r["policy"], "CPU us/completed GET", round(r["server_ns"] / sum(r["done"]) / 1000, 2),
                  "peak KiB", r["peak_kib"], "p99 ms fresh / reuse", r["admission"]["p99_ms"],
                  r["reply"]["p99_ms"], "losses", r["lost"], r["lost_new"], "noticed EOF", r["noticed"])


if __name__ == "__main__":
    runs, repeat = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    report(runs + repeat)
