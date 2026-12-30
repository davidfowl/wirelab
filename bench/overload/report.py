"""Check paired schedules, archive the raw counters and print phase totals."""
import argparse
from collections import Counter
import csv
from itertools import groupby
import json
from pathlib import Path

from . import run, sample

COUNTS = ("offered", "successful", "refused", "skipped", "closing_200", "reconnects")


def check_counts(row):
    sent = row["successful"] + row["refused"] + sum(row["errors"].values())
    if sent + row["skipped"] != row["offered"]:
        raise ValueError("every scheduled offer needs one outcome")
    if bool(row["successful"]) != (row["success_p99_us"] is not None):
        raise ValueError("a refusal cannot earn a successful latency")
    if row["closing_200"] > row["successful"] or row["reconnects"] > sent:
        raise ValueError("invalid close or reconnect count")


def phases(trial):
    windows = trial["windows"]
    if run.recovery(windows) != trial["recovery_ms"]:
        raise ValueError("incorrect recovery time")
    limits = argparse.Namespace(millicores=trial["millicores"], mib=trial["mib"])
    prev = sample.Counters(*trial["initial"])
    for index, item in enumerate(windows):
        check_counts(item)
        when = windows[index + 1]["phase"] if index + 1 < len(windows) else "end"
        if item["publication_phase"] != when or (item["ack_us"] is None) != (when == "silent"):
            raise ValueError("wrong publication interval")
        current = sample.Counters(*item["counters"]) if item["counters"] else None
        expected = run.fresh(prev, current, limits, item["late"])
        if item["pressure"] != (list(expected) if expected is not None else None):
            raise ValueError("measurement does not explain publication")
        prev = None if item["late"] else current

    prior = trial["initial"]
    for phase, entries in groupby(windows, lambda w: w["phase"]):
        rows = list(entries)
        totals = trial["groups"][phase]
        check_counts(totals)
        if any(sum(w[k] for w in rows) != totals[k] for k in COUNTS):
            raise ValueError("phase totals disagree")
        if sum((Counter(w["errors"]) for w in rows), Counter()) != totals["errors"]:
            raise ValueError("phase errors disagree")
        end = rows[-1]["counters"]
        if prior is None or end is None:
            raise ValueError("missing phase boundary, retain raw run without CPU summary")
        seconds = len(rows) * trial["interval_ns"] / 1e9
        yield dict(server=trial["server"], mode=trial["mode"], round=trial["round"], phase=phase,
                   **totals, successful_per_s=round(totals["successful"] / seconds, 1),
                   cpu_ms=round((end[1] - prior[1]) / 1e6, 3),
                   cpu_cores=round((end[1] - prior[1]) / (end[0] - prior[0]), 4),
                   peak_mib=round(max([prior[2]] + [r["counters"][2] for r in rows if r["counters"]]) / 2**20, 3),
                   gaps=sum(w["pressure"] is None for w in rows))
        prior = end


def validate(trials):
    paired = {}
    artifacts = {}
    if not trials:
        raise ValueError("empty recording")
    for trial in trials:
        queue = trial["queue"]
        if queue["owners"] != 8 or abs(queue["connect_send_us"] + queue["queue_wait_us"]
                                      + queue["service_upper_us"] - queue["total_us"]) > 2:
            raise ValueError("invalid ownership or queue clocks")
        name = trial["server"]
        if artifacts.setdefault(name, trial["artifacts"]) != trial["artifacts"]:
            raise ValueError("changed artifact")
        signature = [trial[k] for k in ("millicores", "mib", "interval_ns")]
        signature.extend((row["phase"], row["offered"]) for row in trial["windows"])
        arms = paired.setdefault((name, trial["round"]), {})
        if trial["mode"] in arms:
            raise ValueError("duplicate arm")
        arms[trial["mode"]] = signature
    for arms in paired.values():
        if set(arms) != {"fixed", "adaptive"} or arms["fixed"] != arms["adaptive"]:
            raise ValueError("unmatched runs")
    return [row for trial in trials for row in phases(trial)]


def save(path, trials, totals):
    # Preserve nulls and integer clocks. Encode arrays and error counts as JSON.
    path.mkdir()
    with (path / "windows.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, ["trial", *trials[0]["windows"][0]], lineterminator="\n")
        writer.writeheader()
        for i, trial in enumerate(trials):
            for w in trial["windows"]:
                writer.writerow(dict(trial=i, **{k: v if isinstance(v, str) else json.dumps(v)
                                                 for k, v in w.items()}))
    metadata = [{k: v for k, v in t.items() if k not in ("windows", "groups")} for t in trials]
    (path / "trials.json").write_text(json.dumps(metadata, indent=2) + "\n")
    with (path / "phases.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, totals[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(dict(row, errors=json.dumps(row["errors"])) for row in totals)


def replay(path, *, check=validate, keys=("server", "mode", "round")):
    trials = json.loads((path / "trials.json").read_text())
    for trial in trials:
        trial.update(groups={}, windows=[])
    with (path / "windows.csv").open() as f:
        for row in csv.DictReader(f):
            trial = trials[int(row.pop("trial"))]
            trial["windows"].append({k: v if k in ("phase", "publication_phase") else json.loads(v)
                                     for k, v in row.items()})
    with (path / "phases.csv").open() as f:
        totals = list(csv.DictReader(f))
    for trial in trials:
        for row in totals:
            if all(row[k] == str(trial[k]) for k in keys):
                trial["groups"][row["phase"]] = {k: json.loads(row[k]) if row[k] else None
                                                  for k in (*COUNTS, "errors", "min_lane", "p99_us",
                                                            "success_p99_us", "lag_p99_us")}
    calculated = check(trials)
    for row, stored in zip(calculated, totals, strict=True):
        if any(str(v if v is not None else "") != stored[k] for k, v in row.items() if k != "errors"):
            raise ValueError("phase summary changed")
    return calculated


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--save", type=Path, metavar="RAW_JSONL")
    args = parser.parse_args()
    if args.save:
        trials = [json.loads(line) for line in args.save.read_text().splitlines()]
        save(args.directory, trials, validate(trials))
    for result in replay(args.directory):
        if result["phase"] == "sustained":
            print(result)
