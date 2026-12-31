"""Score the steady offers in paced.py output. This cannot qualify a deployment."""
import argparse
import json
from pathlib import Path

from . import replay

TARGET = 200
STRESS = 2 * TARGET
TAIL_NS = 100_000_000
SECONDS = 30
PERIODS = 20
LANES = replay.LANES
COUNTS = ("scheduled", "attempted", "checked", "refused", "failed", "skipped", "unattempted")


def count(row, key):
    value = row[key]
    if type(value) is not int or value < 0:
        raise ValueError(f"invalid {key}")
    return value


def check_period(row, rate, *, stress=False):
    """Reconcile every scheduled slot before comparing success rates."""
    if type(stress) is not bool or rate not in ((STRESS,) if stress else (TARGET // 2, TARGET)):
        raise ValueError("rate does not match the selected workload")
    lanes = row["lanes"]
    total = count(row, "scheduled")
    if len(lanes) != LANES or not total or total != count(row, "rate") * count(row, "seconds"):
        raise ValueError("inconsistent schedule")
    for key in COUNTS:
        if count(row, key) != sum(count(lane, key) for lane in lanes):
            raise ValueError(f"inconsistent {key}")
    for lane in lanes:
        if (lane["scheduled"] * LANES != total or
                lane["scheduled"] != lane["attempted"] + lane["skipped"] + lane["unattempted"] or
                lane["attempted"] != lane["checked"] + lane["refused"] + lane["failed"]):
            raise ValueError("inconsistent lane accounting")

    misses = []
    if row["rate"] != rate or row["seconds"] != SECONDS:
        misses.append("different traffic window")
    if row["skipped"] or row["unattempted"] or row["failed"]:
        misses.append("unsent or failed offers")
    if 100 * row["checked"] < 99 * total:
        misses.append("under 99% checked")
    if any(100 * lane["checked"] < 95 * lane["scheduled"] for lane in lanes):
        misses.append("a lane under 95% checked")
    if row["attempted"]:
        count(row, "start_lag_p99_ns")
    if not row["checked"] or not 0 < count(row, "due_to_check_p99_ns") <= TAIL_NS:
        misses.append("mixed p99 over budget or absent")
    return misses


def review(path, rate):
    records = [json.loads(line) for line in path.read_text().splitlines()]
    offers = [record for record in records if "offers" in record]
    if not offers or offers[0]["server"] not in ("C#", "Blood", "Rattle"):
        raise ValueError("missing offer windows or unknown server")
    issues = []
    for index, record in enumerate(offers):
        row = record["offers"]
        if record["server"] != offers[0]["server"] or count(row, "period") != index:
            raise ValueError("mixed servers or missing period")
        for reason in check_period(row, rate):
            issues.append(f"period {index}: {reason}")
        if any("turns" in lane for lane in row["lanes"]):
            timing = replay.check(row)
            if timing["slowest_get_ns"] > 2 * replay.SECOND:
                issues.append(f"period {index}: small GET exceeded two seconds")
            if row["skipped"]:
                issues.append(f"period {index}: {timing['busy']} busy skips, {timing['late']} late skips")
        else:
            issues.append(f"period {index}: no individual timings")
    if len(offers) != PERIODS:
        issues.append(f"expected {PERIODS} windows, got {len(offers)}")
    last = records[-1]
    if (type(last.get("periods")) is not int or type(last.get("missed")) is not int or
            last != dict(server=offers[0]["server"], periods=len(offers), missed=0)):
        issues.append("missing or failed final driver record")
    return issues


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--rate", type=int, choices=(TARGET // 2, TARGET), default=TARGET)
    args = parser.parse_args()
    try:
        issues = review(args.record, args.rate)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"Incomplete offer evidence ({type(error).__name__})")
        raise SystemExit(2)
    print(json.dumps({"steady_offer_issues": issues}, indent=2))
    raise SystemExit(int(bool(issues)))
