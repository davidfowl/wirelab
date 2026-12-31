"""Score steady demand in one uninterrupted proxied run. No resource or release verdict."""
import argparse
import gzip
import json
from pathlib import Path
import zlib

from ..run import BUDGET, SLOWEST
from . import attempts, demand, outcomes, recovery, replay, settings, sockets


def windows(row):
    """Partition a validated period-0 clock by due time. Only the run end clips expiry."""
    rate = row["rate"]
    end = row["seconds"] * replay.SECOND
    available = [0] * replay.LANES
    width = rate * demand.SECONDS // replay.LANES
    for start in range(0, row["seconds"], demand.SECONDS):
        offset = start * rate // replay.LANES
        lanes, lag, latency = [], [], []
        busy = slowest = 0
        for index, lane in enumerate(row["lanes"]):
            counts = dict.fromkeys(demand.COUNTS, 0)
            lanes.append(counts)
            for ordinal, outcome, decision, finish in lane["turns"][offset:offset + width]:
                counts["scheduled"] += 1
                counts[outcome] += 1
                if outcome == "unattempted":
                    continue
                if outcome == "skipped":
                    expires = min(end, (ordinal + replay.LANES) * replay.SECOND // rate)
                    busy += available[index] >= expires
                    continue
                available[index] = finish
                counts["attempted"] += 1
                due = ordinal * replay.SECOND // rate
                lag.append(decision - due)
                if outcome == "checked":
                    latency.append(finish - due)
                    if (index + ordinal // replay.LANES) % replay.LANES < 14:
                        slowest = max(slowest, finish - decision)
        totals = {key: sum(lane[key] for lane in lanes) for key in demand.COUNTS}
        yield dict(totals, rate=rate, seconds=min(demand.SECONDS, row["seconds"] - start),
                   lanes=lanes, busy=busy, late=totals["skipped"] - busy, slowest_get_ns=slowest,
                   start_lag_p99_ns=replay.percentile(lag), due_to_check_p99_ns=replay.percentile(latency))


def reconcile(row, summary, issues, start_ns):
    timing = replay.check(row, start_ns=start_ns)
    for key in (*demand.COUNTS, "start_lag_p99_ns", "due_to_check_p99_ns"):
        if summary[key] != row[key] or type(summary[key]) is not type(row[key]):
            raise ValueError(f"driver disagrees on {key}")
    if any(demand.count(summary["timing"], key) != value for key, value in timing.items()):
        raise ValueError("driver timing mismatch")
    duration = demand.SECONDS * demand.PERIODS
    if row["seconds"] != duration:
        issues.append(f"expected {demand.PERIODS} continuous windows of {demand.SECONDS} seconds")
    if row["seconds"] < duration and "attempt_log" not in summary and "origin_port" not in summary:
        # Earlier short trials have only live counts. Keep their timing reports.
        issues.append("no retained nginx attempt log")
    else:
        attempts.check_log(summary.get("attempt_log"), summary.get("origin_port"), row)
    proxy = summary.get("proxy")
    if (not isinstance(proxy, dict) or demand.count(summary, "log_rows") != row["attempted"] or
            any(demand.count(proxy, key) != row[key] for key in ("checked", "refused"))):
        raise ValueError("incomplete proxy comparison")
    return timing


def score(path, rate, *, start_ns=None, split_plan=None, stress=False):
    # Retain all turns and the nginx log without storing a large uncompressed copy.
    with (gzip.open(path, "rt") if path.suffix == ".gz" else path.open()) as stream:
        record, summary = (json.loads(line) for line in stream)
    if record["server"] not in ("C#", "Blood", "Rattle") or summary["server"] != record["server"]:
        raise ValueError("missing or mismatched application")
    row = record["offers"]
    if row["period"] != 0:
        raise ValueError("expected one schedule starting at period zero")
    issues, reports = [], []
    timing = reconcile(row, summary, issues, start_ns)
    if any(key not in summary or type(summary[key]) is not type(value) or summary[key] != value
           for key, value in settings(record["server"]).items()):
        issues.append("missing or different worker or connection settings")
    if "recovery" not in summary:
        issues.append("missing recovery observation")
    elif reason := recovery.check(summary["recovery"], row):
        issues.append(reason)
    if summary["errors"] != []:
        issues.append("driver reported errors")
    if summary["drained"] is not True:
        issues.append("shutdown did not complete")
    if demand.count(summary, "free") != BUDGET:
        issues.append("upload credit did not return")
    for i, window in enumerate(windows(row)):
        misses = demand.check_period(window, rate, stress=stress)
        if window["slowest_get_ns"] > SLOWEST * replay.SECOND:
            misses.append("small GET exceeded two seconds")
        if window["skipped"]:
            misses.append(f"{window['busy']} busy skips, {window['late']} late skips")
        issues.extend(f"window {i}: {reason}" for reason in misses)
        window["least_checked"] = min(lane["checked"] for lane in window.pop("lanes"))
        reports.append(dict(window, window=i))
    if (any(sum(w[k] for w in reports) != row[k] for k in demand.COUNTS) or
            any(sum(w[k] for w in reports) != timing[k] for k in ("busy", "late")) or
            max(w["slowest_get_ns"] for w in reports) != timing["slowest_get_ns"]):
        raise ValueError("windows disagree with whole-run timing")
    result = dict(server=record["server"], start_ns=row.get("start_ns"), ready_ns=row.get("ready_ns"),
                  windows=reports, steady_offer_issues=issues)
    if split_plan is not None:
        from .split import application, proxy
        result["proxy_cost"] = proxy.score(split_plan, summary)
        if split_plan["server"] == "C#":
            result["application"] = application.score(split_plan, row, summary)
    if "outcomes" in summary:
        if summary["drained"] is not True:
            raise ValueError("outcomes require a successful drain")
        result["outcomes"] = outcomes.reconcile(summary)
    if "plan_sha256" in summary or "plan_sha256" in record:
        for key in ("plan_sha256", "origin_identity"):
            if not record.get(key) or record[key] != summary.get(key):
                raise ValueError("different traffic batch and summary")
        if "candidate" in summary:
            result["candidate"] = summary["candidate"]
            result["opening"] = summary["opening"]
            if "driver_accepted_ns" in result["opening"]:
                from .split.receipt import check_tail
                check_tail(row, summary["recovery"], result["opening"])
        observed = summary.get("recovery", {})
        listener = observed.get("baseline", {}).get("listener")
        if listener is not None:
            sockets.validate(listener)
            if listener["port"] != summary.get("origin_port"):
                raise ValueError("listener differs from nginx upstream")
            for key in ("first", "last"):
                if key not in observed and "expired_ns" in observed:
                    continue
                current = observed.get(key, {}).get("listener")
                sockets.validate(current)
                if current != listener:
                    raise ValueError("listener changed before recovery")
            result["listener"] = listener
        for key in ("plan_sha256", "nginx", "template", "app", "origin_identity"):
            result[key] = summary.get(key)
    return result


def review(path, rate):
    return score(path, rate)["steady_offer_issues"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--start-ns", type=int, help="expected start on the driver's monotonic clock")
    parser.add_argument("--rate", type=int, choices=(demand.TARGET // 2, demand.TARGET), default=demand.TARGET)
    args = parser.parse_args()
    try:
        report = score(args.record, args.rate, start_ns=args.start_ns)
    except (OSError, EOFError, zlib.error, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"Incomplete continuous evidence ({type(error).__name__})")
        raise SystemExit(2)
    print(json.dumps(report, indent=2))
    raise SystemExit(int(bool(report["steady_offer_issues"])))
