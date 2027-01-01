"""Replay recorded arrivals, nginx attempts, both process costs and recovery."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

from bench.rollout.receipts.replay import require
from bench.soak import run
from evidence.server_build import edge
from evidence.server_build.b9923a21.rollout import samples
from evidence.server_build.b9923a21.rollout.run import targets
from .. import attempts, demand, outcomes, proxied, recovery, replay
from .measure import ORDER, instrument
from .run import CONFIG, HERE, NGINX


def cost(before, after):
    def delta(first, last):
        for field in ("pid", "start_ticks", "group_inode"):
            require(demand.count(first, field) == demand.count(last, field) > 0, "changed process")
        value = demand.count(last, "cpu_ns") - demand.count(first, "cpu_ns")
        require(value >= 0, "decreasing CPU time")
        return value

    processes = [before["origin"], *before["nginx"]]
    require(len(processes) == len({p["pid"] for p in processes}) == 4, "expected origin, master and two workers")
    origin = delta(before["origin"], after["origin"])
    nginx = sum(delta(a, b) for a, b in zip(before["nginx"], after["nginx"], strict=True))
    return dict(origin_ns=origin, nginx_ns=nginx, origin_rss_kib=after["origin"]["rss_kib"],
                nginx_rss_kib=sum(p["rss_kib"] for p in after["nginx"]))


def check_limits(before, after):
    require("limits" in before and "limits" in after, "missing hosted resource records")
    samples.validate([before["limits"], after["limits"]])
    for record in (before, after):
        limits = record["limits"]
        require(record["began_ns"] <= limits["began_ns"] <= limits["ended_ns"] <= record["ended_ns"]
                and all(limits["identity"][k] == record["origin"][k] for k in ("pid", "start_ticks", "group_inode"))
                and all(p["group_inode"] != record["origin"]["group_inode"] for p in record["nginx"]),
                "wrong origin placement or resource sample time")
    return dict(group_inode=after["origin"]["group_inode"], peak_bytes=after["limits"]["peak_bytes"])


def report(root, name, capture):
    path = root / (name + ".jsonl")
    data = path.read_bytes() if path.exists() else gzip.decompress(path.with_suffix(".jsonl.gz").read_bytes())
    record, summary = map(json.loads, data.splitlines())
    template = capture["baseline"] if name.startswith("a") else sha256(instrument(CONFIG.read_text()).encode()).hexdigest()
    require(record["server"] == summary["server"] == "C#" and summary["nginx"] == NGINX
            and summary["template"] == template and summary["connections"] == 64, "different workload")
    offers = record["offers"]
    require(offers["period"] == 0 and offers["seconds"] == 30 and offers["rate"] == 100, "wrong schedule")
    require(replay.check(offers) == summary["timing"], "wrong timing")
    misses = demand.check_period(offers, 100)
    for field in demand.COUNTS:
        require(offers[field] == summary[field], "wrong totals")
    require(attempts.check_log(summary["attempt_log"], summary["origin_port"], offers) == summary["proxy"],
            "wrong nginx attempts")
    outcomes.reconcile(summary)
    require(summary["drained"] is True and summary["free"] == run.BUDGET, "missing drain or credit")
    recovered = summary["recovery"]
    if reason := recovery.check(recovered, offers):
        misses.append(reason)
    end = recovered.get("expired_ns", recovered.get("observed_ns"))
    before, after = (summary["cost"][k] for k in ("before", "after"))
    start = offers["start_ns"]
    require(before["began_ns"] <= before["ended_ns"] <= start < start + end <= after["began_ns"] <= after["ended_ns"],
            "cost does not cover the window and recovery")
    require(summary["due_to_check_p99_ns"] == offers["due_to_check_p99_ns"] and
            capture["exits"][name] in (0, 1) and (not summary["errors"] or capture["exits"][name] == 1),
            "wrong latency or exit")
    placement = {}
    if capture.get("hosted") or "limits" in before or "limits" in after:
        placement = check_limits(before, after)
    return dict(name=name, **placement, checked=offers["checked"], skipped=offers["skipped"], refused=offers["refused"],
                resets=summary["resets"], burst_checked=summary["burst_checked"],
                p99_ns=offers["due_to_check_p99_ns"], recovery_ns=end - offers["seconds"] * replay.SECOND,
                exit=capture["exits"][name], misses=misses, errors=summary["errors"], **cost(before, after))


def compare(root, *, hosted=False):
    capture = json.loads((root / "capture.json").read_bytes())
    require(capture["complete"] is True and capture["build"] == targets()[1].identity()
            and capture["runtime"] == "11.0.1" and capture["nginx"] == NGINX
            and capture["baseline"] == edge.fingerprint(proxied.TEMPLATE)
            and capture["deployment"] == edge.fingerprint(CONFIG), "different archived inputs")
    require(not hosted or capture.get("hosted") is True, "expected hosted comparison")
    rows = [report(root, name, capture) for name in ORDER]
    if capture.get("hosted"):
        require(len({r["group_inode"] for r in rows}) == len(ORDER), "reused cgroup")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE / "results")
    parser.add_argument("--hosted", action="store_true")
    args = parser.parse_args()
    rows = compare(args.folder, hosted=args.hosted)
    for row in rows:
        print(json.dumps(row))
    if any(r["exit"] or r["misses"] or r["errors"] for r in rows):
        raise SystemExit(1)
