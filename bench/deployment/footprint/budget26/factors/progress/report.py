"""Replay client scheduling, entry bounds and suspension windows together."""
from collections import Counter
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ....residency.pauses import report as pauses
from ....residency.progress import report as application, replay
from ...paced import report as parent
from . import capture
from .capture import HERE, PEERS, WAVES, GROUPS, require


def read(folder):
    with (folder / "trials.jsonl").open() as log:
        pins = json.loads(next(log))
        trials = list(map(json.loads, log))
    changed = capture.validate(pins, archived=folder == HERE)
    if changed:
        print("Rebuilt inputs differing from previous study", *changed)
    if folder != HERE:
        require(pins == capture.artifacts(folder), "changed inputs")
    return rows(pins, trials)


def rows(pins, trials):
    seen, result = set(), []
    require(len(trials) == len(list(capture.schedule())), "launch count")
    hard = trials[0]["config"]["GCHeapHardLimit"]
    require(type(hard) is int and hard > 32 << 20, "heap limit")
    for plan, trial in zip(capture.schedule(), trials, strict=True):
        batch, arm = plan
        require((trial["batch"], trial["arm"]) == plan and
                trial["binary"] == pins[capture.key(arm, False)], "launch identity")
        config = trial["config"]
        require(config == dict(GCHeapHardLimit=hard, TotalAvailableMemoryBytes=hard,
                               GCRegionSize=0, GCConserveMem=0,
                               GCGen0MaxBudget=(200 if arm == "stock" else 2) << 20), "GC settings")
        # Reuse the entry checker, which predates the two extra configuration keys.
        shared = {k: str(config[k]) for k in ("GCHeapHardLimit", "TotalAvailableMemoryBytes", "GCConserveMem")}
        previous = -1
        counts = [0, 0, 0]
        require(len(trial["groups"]) == GROUPS, "group count")
        for i, group in enumerate(trial["groups"], 1):
            offset = group["offset"]
            require(type(offset) is int and offset > previous and (i > 1 or offset == 0), "group clock")
            low, high = group["counts"]
            for gen, (a, b) in enumerate(zip(counts, low, strict=True)):
                if i > 1:
                    starts = trial["events"]["starts"]
                    require(b - a == sum(previous <= t < offset and depth >= gen for t, depth, _ in starts),
                            "between-group GC count")
            counts = high
            previous = offset + group["sample_times"][-1]
            stamp = tuple(group["wave_ns"])
            require(stamp not in seen, "repeated wave trace")
            seen.add(stamp)
            name = f"{arm} group {i}"
            row = dict(group, batch=batch, arm=name, server=name, senders=PEERS, config=shared,
                       events=capture.relative(trial["events"], offset),
                       calibration=[t - offset for t in trial["calibration"]])
            result.append(row)
    return result


def window(row):
    # Entry bounds are relative to go. EventPipe uses the counter sample as zero.
    go, latest, intervals = pauses.checked_window(row)
    lo, hi = application.bounds(row)
    require(go <= go + lo <= go + hi <= latest, "origin outside driver bracket")
    return go + lo, go + hi, intervals


def lean(path, inputs, answers):
    require(bool(inputs), "no observations")
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", path],
                                     input="\n".join(inputs) + "\n", text=True, timeout=90)
    require(actual.splitlines() == answers, f"{path.stem} disagreement")
    print(len(inputs), path.stem, "decisions matched Lean")


def vigil(rows):
    parent.vigil(rows)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "entry.trace"
        path.write_text(replay.render(rows))
        output = subprocess.check_output(["vigil/bin/vigil", "judge", replay.MODEL, path,
                                          "--unit", "ns"], text=True, timeout=90)
    count = sum(line.startswith("ok   ") for line in output.splitlines())
    require(count == 2 * WAVES * len(rows) and "not judged" not in output, "entry coverage")
    print(count, "entry endpoints matched Vigil")


def partition(record):
    w, _, low, high, checked = record[5:]
    return PEERS - w, w - high, w - low, low - checked, high - checked


def deadline(verified, end, period, inputs, answers):
    # For a missed wave the entire budget precedes finish. A suspension
    # after this window might delay completion but cannot start the miss.
    lo, hi, intervals = verified
    result = "never"
    for start, stop in intervals:
        case = lo, hi, end - period, end, start, stop
        label = pauses.overlap(*case)
        inputs.append(" ".join(map(str, case)))
        answers.append(label)
        if label == "always" or result == "never":
            result = label
    return result


def report(rows):
    parent.paced.verify(rows)
    inputs, answers, budgets, parts, cases, kinds = [], [], [], [], [], []
    stats, late = Counter(), Counter()
    for row in rows:
        arm = row["arm"].split()[0]
        verified = window(row)
        active = pauses.decisions(row, verified, inputs, answers)
        scheduled = pauses.decisions(row, verified, inputs, answers, scheduled=True)
        for wave, (record, entry, a, s) in enumerate(zip(
                row["progress"], application.decisions(row), active, scheduled, strict=True)):
            args, kind, inherited = entry
            stage, overlap, _ = a
            require(stage == s[0] == ("on time" if kind == "ontime" else
                    "continued" if inherited else "first"), "miss classification")
            stats[arm, stage, overlap, s[1]] += 1
            if stage != "on time":
                label = deadline(verified, args[2], row["interval_ns"], inputs, answers)
                late[arm, stage, label] += 1
                if stage == "first" and s[1] != "never" and label == "never":
                    lo, hi, intervals = verified
                    end = args[2]
                    gap = min(a - hi - end for a, b in intervals
                              if pauses.overlap(lo, hi, end - row["interval_ns"], args[-1],
                                                a, b) != "never")
                    print(row["batch"], row["arm"], "wave", wave + 1,
                          "first overlapping suspension at least", gap, "ns after deadline")
                late[arm, stage, "total"] += PEERS - record[-1]
                late[arm, stage, "before"] += PEERS - record[5]
                late[arm, stage, "unreleased"] += PEERS * (row["release_lag_ns"][wave] > row["interval_ns"])
            cases.append(" ".join(map(str, args)))
            kinds.append(kind)
            budgets.append(" ".join(map(str, [PEERS, record[5], *record[7:]])))
            parts.append(" ".join(map(str, partition(record))))
    lean(application.HERE / "Bounds.lean", cases, kinds)
    lean(HERE / "Partition.lean", budgets, parts)
    lean(pauses.HERE / "Overlap.lean", inputs, answers)
    vigil(rows)
    print(sum(r["checked"] + r["warm"] + r["final"] for r in rows), "GETs",
          sum(r["cgroup"]["nr_throttled"] for r in rows), "throttled periods")
    print("max origin uncertainty ns", max(hi - lo for lo, hi in map(application.bounds, rows)))
    for arm in ("stock", "library2"):
        matches = [r for r in rows if r["arm"].startswith(arm + " ")]
        for stage in ("first", "continued", "on time"):
            print(arm, stage, "active then scheduled always/maybe/never",
                  *(sum(n for key, n in stats.items() if key[:2] == (arm, stage) and key[i] == label)
                    for i in (2, 3) for label in ("always", "maybe", "never")))
            if stage != "on time":
                print(arm, stage, "due to deadline always/maybe/never",
                      *(late[arm, stage, label] for label in ("always", "maybe", "never")))
                print(arm, stage, "late, pre-write, unreleased",
                      *(late[arm, stage, metric] for metric in ("total", "before", "unreleased")))
        for i in range(GROUPS + 1):
            group = [r for r in matches if not i or r["arm"] == f"{arm} group {i}"]
            records = [x for r in group for x in r["progress"]]
            print(arm, i or "all", "late, pre-write, before entry, after entry",
                  sum(PEERS - x[9] for x in records), *map(sum, zip(*map(partition, records))),
                  "median server/driver CPU us per GET, scheduled p99 ms",
                  *(round(median(r[k] / r["checked"] / 1000 for r in group), 2)
                    for k in ("cpu_ns", "client_cpu_ns")),
                  round(median(r["scheduled_us"][1] / 1000 for r in group), 2))


if __name__ == "__main__":
    with (patch.object(capture.entry, "WAVES", WAVES), patch.object(parent.first, "WAVES", WAVES),
          patch.object(parent.paced.clocks, "WAVES", WAVES)):
        report(read(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE))
