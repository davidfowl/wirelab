"""Report paired medians. Never discard a slow run or an incomplete pair."""
import csv
from pathlib import Path
from statistics import median
import sys

from bench.blood.scans.run import schedule, workloads


def host_schedule(rows, pairs):
    sequence = [(int(r["pair"]), int(r["position"]), r["build"], r["case"]) for r in rows]
    for abba in (False, True):
        expected = [(pair, position, name, case)
                    for pair, position, name, order in schedule(pairs, abba)
                    for case in order]
        if sequence == expected:
            return "ABBA" if abba else "alternating"
    raise ValueError("wrong workload order")


def summarize(case, metric, base, changed, *, by_order=True):
    delta = [100 * (y / x - 1) for x, y in zip(base, changed)]
    order = f" AB {median(delta[::2]):+6.1f}% BA {median(delta[1::2]):+6.1f}%" if by_order else ""
    print(f"{case:6s} {metric:10s} {median(base):10.1f} {median(changed):10.1f}"
          f" {median(delta):+6.1f}% {sum(d < 0 for d in delta):2d}/{len(delta)} lower{order}")


def host_rates(rows, metric, width):
    rates = []
    for name in ("baseline", "candidate"):
        samples = [r for r in rows if r["build"] == name]
        step = width * len(workloads())
        values = []
        for start in range(0, len(samples), step):
            group = samples[start:start + step]
            values.append(sum(int(r[metric]) for r in group) / sum(int(r["requests"]) for r in group))
        rates.append(values)
    return rates


def report(path):
    with path.open() as data:
        rows = list(csv.DictReader(data))
    if not rows:
        raise ValueError("empty measurement")
    native = "cpu_ns" not in rows[0]
    cases = [case for case, (_, cut) in workloads().items() if not native or cut is None]
    columns = ["wall_ns"] if native else ["cpu_ns", "wall_ns", "p99_ns", "rss_kib"]
    if native and "process_ns" in rows[0]:
        columns.append("process_ns")
    values = {}
    for row in rows:
        pair, position = int(row["pair"]), int(row["position"])
        key = row["case"], pair, row["build"]
        if pair < 0 or row["case"] not in cases:
            raise ValueError(f"unknown pair or workload {key}")
        if int(row["requests"]) <= 0 or any(int(row[name]) <= 0 for name in columns):
            raise ValueError(f"nonpositive sample {key}")
        if key in values or row["build"] not in ("baseline", "candidate"):
            raise ValueError(f"duplicate or unknown run {key}")
        if position != ((pair % 2) ^ int(row["build"] == "candidate")):
            raise ValueError(f"bad ordering {key}")
        values[key] = row
    pairs = max(int(row["pair"]) for row in rows) + 1
    if pairs % 2 or len(values) != len(cases) * 2 * pairs:
        raise ValueError(f"unbalanced {path}")
    order = "probe" if native else host_schedule(rows, pairs)
    print(path, pairs, "pairs", order)
    for case in cases:
        for metric in columns:
            base, changed = [], []
            for pair in range(pairs):
                a, b = (values[case, pair, name] for name in ("baseline", "candidate"))
                if a["requests"] != b["requests"]:
                    raise ValueError("different sample counts")
                count = int(a["requests"]) if metric in ("cpu_ns", "wall_ns", "process_ns") else 1
                base.append(int(a[metric]) / count)
                changed.append(int(b[metric]) / count)
            summarize(case, metric, base, changed)
    if not native:
        # Six cases on one host share scheduling and startup conditions.
        # Weight them by request count and compare one value per host.
        for metric in ("cpu_ns", "wall_ns"):
            summarize("host", metric, *host_rates(rows, metric, 1))
            if order == "ABBA":
                summarize("group", metric, *host_rates(rows, metric, 2), by_order=False)


if __name__ == "__main__":
    for filename in sys.argv[1:]:
        report(Path(filename))
