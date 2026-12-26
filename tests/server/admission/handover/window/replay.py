"""Validate the saved schedules independently of which policies passed."""
from collections import Counter
from pathlib import Path
from statistics import median

from ..check import violation
from ..clock.control import DELAY_NS
from ..clock.replay import controls, explain, ordered, read, require
from . import decision
from .build import KINDS, POLICIES
from .run import schedule

HERE = Path(__file__).parent
PLAN = {"series": (["waiter", "crowded", "busy", "split", "idle", "silent", "started", "full", "paired"], False),
        "reuse": (["reuse"], False), "compete": (["waiter", "reuse"], True),
        "repeat": (["crowded", "busy"], False)}


def reuse(row, *, delay_ns=DELAY_NS):
    require(row["target_ns"] == row["initial_ns"] + delay_ns, "wrong reuse delay")
    ordered([row["initial_ns"], row["start_ns"], row["connected_ns"], row["sent_ns"], row["received_ns"]])
    ordered([row["sent_ns"], row["target_ns"], row["reuse_send_ns"]])
    require(row["waiter_ok"] is (row["duration_ms"] < 1000), "wrong waiter verdict")
    if row["passed"]:
        ordered([row["reuse_send_ns"], row["reuse_sent_ns"], row["reuse_reply_ns"]])
        require(row["reuse_send_ns"] <= row["received_ns"] and row["waiter_ok"] and row["announced"]
                and "reuse_error" not in row, "missing announced reply or waiter")
    else:
        require(row["error"] == "oldest peer lost reuse" and "reuse_reply_ns" not in row
                and "reuse_error" in row, "unexplained reuse failure")
        ordered([row["reuse_send_ns"], row["reuse_failed_ns"]])
    if row["kind"] == "probe":
        idle, worker = row["idle_ns"], row["oldest"]
        require(len(idle) == 7 and idle[0] < min(idle[1:]) and worker["idle"] == [idle[0]] * 2
                and row["same_slot"], "wrong original peer")
        ordered([max(idle), row["announced_ns"], row["accepted_ns"], row["start_ns"],
                 worker["leave"][0], row["tenth_accept_ns"], row["received_ns"]])
        if row["passed"]:
            require(worker["admit"][1] == 2 and worker["reply"][1] == 1 and "retire" not in worker,
                    "worker did not announce reuse")
            ordered([row["reuse_send_ns"], worker["admit"][0], worker["reply"][0], worker["leave"][0]])
        else:
            require(all(k in worker for k in ("notice", "select", "probe", "retire")),
                    "missing reuse decision")
            ordered([row["start_ns"], worker["notice"][0], worker["select"][0], worker["probe"][0],
                     worker["retire"][0], worker["leave"][0], row["reuse_send_ns"]])
            require(worker["probe"][1] == worker["retire"][1] == idle[0], "different reuse interval")


def audit(row, *, reuse_ns=DELAY_NS):
    case = row["case"]
    require(row["passed"] is ("error" not in row), "contradictory verdict")
    for k in ("server_ns", "client_ns", "elapsed_ns", "before_kib", "after_kib", "peak_kib"):
        require(type(row[k]) is int and row[k] > 0, "missing measurement")
    if case in ("waiter", "reuse"):
        duration = (row["received_ns"] - row["start_ns"]) / 1e9 * 1000
        require(duration > 0 and duration == row["duration_ms"], "wrong waiter duration")
        if case == "reuse":
            reuse(row, delay_ns=reuse_ns)
        else:
            require(row["passed"] is (duration < 1000), "changed deadline")
    elif case in ("busy", "split"):
        require(len(row["per_client"]) == 8 and all(0 <= n <= 41 for n in row["per_client"])
                and row["replies"] == sum(row["per_client"]) and row["failed"] == len(row["losses"])
                and row["unattempted"] >= 0
                and row["replies"] + row["failed"] + row["unattempted"] == 328, "busy counts")
        if row["passed"]:
            require(row["replies"] == 328 and row["overlap"] == 8 and row["waiter_ms"] is not None,
                    "busy progress missing")
            if row["kind"] == "probe":
                require(row["pressure_slots"] == 8 and 0 <= row["waiter_accept_ms"] <= row["waiter_ms"] + .001,
                        "missing worker overlap")
    elif case in ("crowded", "full", "paired"):
        require(row["batches"] >= max(row["announced"], 16 * row["least"] if case != "full" else 8 * row["least"])
                and row["least"] >= 0, "impossible reply count")
        require(violation(case, row) == row.get("error"), "wrong workload verdict")
    else:
        require(row["passed"] and 0 < row["waiter_ms"] < 1000, "unverified idle admission")
        if case == "started":
            require(row["idle_ms"] >= 100, "idle clock started early")


def review():
    rows, builds, waiters = [], None, []
    decisions = {p: [] for p in POLICIES}
    for name, (cases, compete) in PLAN.items():
        info, *batch = read(HERE / (name + ".jsonl"))
        require(info["blocks"] == 2 and info["cases"] == cases and info.get("compete", False) is compete,
                "changed workload schedule")
        if builds is None:
            builds = info["builds"]
            require(set(builds) == {f"{p}/{k}" for p in POLICIES for k in KINDS}
                    and len(set(builds.values())) == 6, "expected six builds")
        require(info["builds"] == builds and info["cpus"] == [0, 1], "build or CPU changed")
        for r, point in zip(batch, schedule(cases, 2, compete), strict=True):
            require(tuple(r[k] for k in ("block", "case", "load", "kind", "policy")) == point, "trial order")
            audit(r)
            if r["kind"] == "probe":
                if r["case"] == "waiter":
                    waiters.append(r)
                if r["case"] == "reuse" and not r["passed"]:
                    oldest = r["oldest"]
                    decisions[r["policy"]].extend((oldest["idle"][0], *oldest[k]) for k in ("notice", "select"))
                if r["case"] == "crowded":
                    for peer in r["selected"]:
                        explain(peer, decisions[r["policy"]])
            rows.append(r)
    decision.check(waiters)
    for policy, triples in decisions.items():
        if triples:
            limits = decision.thresholds(policy, triples)
            for (mine, now, _), limit in zip(triples, limits, strict=True):
                require(now - mine >= limit, "early retirement")
    unmoved = read(HERE / "unmoved.jsonl")
    controls(unmoved)
    require(all(x[2] == 0 for r in unmoved for x in r["selected"]["worker"]
                if x[0] in ("notice", "select")), "unexpected move")
    return rows


if __name__ == "__main__":
    rows = review()
    for policy in POLICIES:
        launches = [r for r in rows if r["policy"] == policy]
        failures = Counter((r["case"], r["error"]) for r in launches if not r["passed"])
        print(policy, len(launches), "launches, failures", dict(failures))
        for case in ("crowded", "busy"):
            plain = [r for r in launches if r["case"] == case and r["kind"] == "plain"]
            if plain:
                print(case, "median server us per verified reply",
                      round(median(r["server_ns"] / 1000 / (r["batches"] if case == "crowded" else
                                   r["replies"] + int(r["waiter_ms"] is not None)) for r in plain), 1),
                      "max peak KiB", max(r["peak_kib"] for r in plain))
