"""Retain portable failures and bound when the last LF could have reached the client."""
import argparse
from pathlib import Path
import subprocess

from .. import replay as pair
from ....decision.affinity.completion.runtime.stop import replay as stop
from ....load_results import common_start
from ....replay import SECOND, ordered, require

HERE = Path(__file__).parent
CONTROLS = (("none", "none", "passed"), ("none", "host", "late stop"),
            ("none", "reader", "late stop"), ("check", "none", "check"), ("report", "none", "report"))


def recovery(row):
    """mixed_report samples elapsed time after each receive, before reading the next."""
    tail = row.get("observation", {}).get("reports")
    if tail is None:
        return
    origin = round(row["portable"]["2"]["origin"] * SECOND)
    writer = row["observation"]["writer"]
    lines = row["lines"][writer-1:]
    samples = []
    for i, ((text, ms), (name, read)) in enumerate(zip(tail, lines, strict=True)):
        require(text == name and type(ms) in (float, int) and ms == round(ms, 1), "wrong report")
        last = lines[i+1][1] if i+1 < len(lines) else row["end"]
        samples.append((ms, read, last))
    common_start(origin, origin, samples)


def samples(row):
    for key, points in row["points"].items():
        remaining = sum(len(text.encode("ascii")) + 1 for text, _ in row["lines"][int(key)-1:4])
        report = row["reports"].get(key)
        for sample in points + ([report] if report else []):
            yield sample, remaining


def check_prefixes(rows):
    args, expected = [], []
    for row in rows:
        for sample, remaining in samples(row):
            fields = sample["pending"], remaining, row["stop_report"]["pending"]
            args.append(",".join(map(str, fields)))
            expected.append(str(max(0, fields[0] - remaining)))
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      HERE / "Prefix.lean", *args], text=True, timeout=60,
                                     stderr=subprocess.STDOUT)
    require(output.splitlines() == expected, "Lean stop prefix")
    return len(args)


def publication(row, delay="none"):
    """One reader. The preceding writer reports have already been consumed."""
    require(row["stop_delay"] == delay, "unexpected stop delay")
    recovery(row)
    point = row["stop_report"]
    host = point["host"]
    require(host.keys() == set(stop.HOST) and "received" in point, "incomplete stop")
    ordered(row["clock"]["armed"], *(host[k] for k in stop.HOST), row["end"])
    # Decision.Dump requires Sampled after both Observe calls have returned.
    ordered(row["third"]["end"], host["dumped"])
    ordered(max(w["returning"] for w in row["writers"]), host["listener"])
    ordered(max(w["printed"] for w in row["writers"]), host["joined"])
    writing, printed = host["writing"], host["printed"]
    received, returned = point["received"], point["returned"]
    before, after = point["before"], point["after"]
    require(row["lines"][4][0] == stop.STOP, "wrong stop")
    ordered(row["lines"][3][1], before[0], point["checked"], received,
            after[0], returned, row["lines"][4][1], row["end"])
    ordered(writing, received)
    n = point["pending"]
    size = len(stop.STOP.encode("ascii")) + 1
    require(type(n) is int and 0 <= n <= size and (not n or writing <= point["checked"])
            and (n == size or printed >= before[0]), "impossible stop pipe count")
    # control_line consumes exactly through LF. A prefix of the stop
    # line visible at any earlier sample must still be present here.
    for sample, remaining in samples(row):
        prefix = sample["pending"] - remaining
        require(prefix <= n and (prefix <= 0 or writing <= sample["checked"]),
                "impossible earlier stop prefix")
        if printed < sample["before"][0]:
            require(prefix == size, "missing complete stop")
    key = max(row["client"])
    last = row["reports"][key]["after"] if key in row["reports"] else row["client"][key][1]
    first = row["client"]["2"][0]
    for i in (1, 2):
        require(type(before[i]) is int and type(after[i]) is int and
                last[i] <= before[i] <= after[i], "reversed stop counters")
    require(sum(after[i] - first[i] for i in (1, 2)) <= row["end"] - row["begin"],
            "impossible client charge")
    limit = round(row["portable"]["2"]["origin"] * SECOND) + 2 * SECOND
    if delay == "host":
        require(host["dumped"] <= limit < writing and writing - host["dumped"] >= 1_200_000_000,
                "host delay did not cross deadline")
    elif delay == "reader":
        require(received <= limit < returned and returned - received >= 1_200_000_000,
                "reader delay did not cross deadline")


def controls(rows, pin, cpus, reverse=False):
    previous = 0
    cases = reversed(CONTROLS) if reverse else CONTROLS
    for row, (hold, delay, outcome) in zip(rows, cases, strict=True):
        require(row["binaries"] == pin, "changed control adapter")
        result, _ = pair.trial(row, cpus, 0, True, None, previous, {}, hold)
        require(result == outcome, "unexpected control result")
        publication(row, delay)
        previous = row["end"]


def early_callbacks(rows):
    minimum = SECOND - pair.TICK_MS * 1_000_000
    return [(i, row["clock"]["callback"] - row["clock"]["arm"])
            for i, row in enumerate(rows, 1) if row["traced"] and
            row["clock"]["callback"] - row["clock"]["arm"] < minimum]


def observations(folder, data):
    """These pipe observations are separate from the portable and timer verdicts."""
    trials = data[:-2]
    traced = []
    for row in trials:
        if row["traced"]:
            publication(row)
            traced.append(row)
        else:
            require("stop_report" not in row and "stop_delay" not in row, "instrumented ordinary host")
    for name, reverse in (("controls", False), ("review", True)):
        rows = pair.records(folder / (name + ".jsonl"))
        controls(rows, data[-1]["hosts"][1], trials[0]["cpus"], reverse)
        traced.extend(rows)
    args, expected = [], []
    for row in traced:
        h, r = row["stop_report"]["host"], row["stop_report"]
        fields = h["writing"], h["printed"], r["received"], r["returned"]
        args.append(",".join(map(str, fields)))
        expected.append(f"{fields[3] - min(fields[1:3])} {fields[3] - fields[0]}")
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      stop.HERE / "Report.lean", *args], text=True, timeout=60)
    require(output.splitlines() == expected, "Lean stop bounds")
    return len(args), pair.check_lean(traced), check_prefixes(traced)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    folder = parser.parse_args().folder
    data = pair.records(folder / "pair.jsonl")
    print("Early callbacks (stop, ns from arm)", early_callbacks(data[:-2]))
    print("Lean samples (stops, writer, prefix)", observations(folder, data))
    # Run the original strict check last so its failure cannot hide the
    # independent pipe results. Do not turn an invalid trace into a pass.
    try:
        misses = pair.episode(data)
    except ValueError as exc:
        raise SystemExit(f"Paired replay rejected: {exc}") from exc
    print("Portable or overlap misses", misses)
    raise SystemExit(int(bool(misses)))
