"""Validate the sleep enclosing each observed native wait."""
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from tests.library import busy_progress as progress
from tests.server.admission.busy_gap.report import trial
from tests.server.admission.receive_stamps import report as receive, summary as saved
from .run import schedule

HERE = Path(__file__).resolve().parent
LIMIT = 100_000_000


def metadata(settings):
    client, server = settings["client"], settings["other"]
    if client == server or any(type(cpu) is not int or cpu < 0 for cpu in (client, server)):
        raise ValueError("wrong affinity")
    hashes = settings["builds"]
    if (set(hashes) != {"Example.dll", "Http11.dll", "idle_slots.py", "Meter.dll", "sleep_return.so"} or
            any(not re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes.values())):
        raise ValueError("missing or invalid build identity")
    return {key: value for key, value in hashes.items() if key != "Meter.dll"}


def kind(sample):
    before, entry, deadline, marker, after = sample
    if (any(type(t) is not int or t < 0 for t in sample) or
            not before <= entry <= deadline <= marker <= after or deadline - entry != progress.PAUSE):
        raise ValueError("invalid sleep timestamp")
    if marker - entry >= LIMIT:
        return "native"
    if marker - before >= LIMIT:
        return "entry"
    return "after" if after - before >= LIMIT else "short"


def waits(trace, arm):
    for index, peer in enumerate(trace["clients"]):
        if arm == "native":
            markers = peer.get("markers", [])
            if len(markers) != len(peer["sleep"]):
                raise ValueError("missing native marker")
        elif "markers" in peer:
            raise ValueError("unexpected native markers")
        for number, (before, after) in enumerate(peer["sleep"], 2):
            sample = [before, *markers[number - 2], after] if arm == "native" else [before, after]
            if arm == "native":
                kind(sample)
            # The original driver sleeps once after its last verified reply.
            # That sleep cannot precede another attempt.
            if number < len(peer["sends"]):
                yield index, number, sample


def collect(trace, arm, result):
    by_send = {(i, n): sample for i, n, sample in waits(trace, arm)}
    values = list(by_send.values())
    for miss in result["misses"]:
        if miss["number"] > 1:
            sample = by_send[miss["index"], miss["number"]]
            miss["sleep"] = [sample[0], sample[-1]]
            if arm == "native":
                miss["native"] = sample
    result["sleeps"] = len(values)
    result["long"] = sum(s[-1] - s[0] >= LIMIT for s in values)
    result["sleep_ms"] = progress.distribution([s[-1] - s[0] for s in values])
    if arm == "native":
        result["kinds"] = dict(Counter(map(kind, values)))
        result["longest"] = max(values, key=lambda s: s[-1] - s[0])
        for name, i in (("entry", 0), ("overshoot", 2), ("after", 3)):
            result[name + "_ms"] = progress.distribution([s[i + 1] - s[i] for s in values])


def percentiles(values, minimum=0):
    if set(values) != {"50", "99", "100"}:
        raise ValueError("missing percentile")
    for q in ("50", "99", "100"):
        value = values[q]
        if type(value) not in (int, float) or not math.isfinite(value) or value < minimum:
            raise ValueError("invalid or decreasing percentile")
        minimum = value


def check_crossings(values, count, crossings, threshold):
    # A displayed value equal to the boundary may be rounded from either side.
    for q in (50, 99, 100):
        rank = (count * q + 99) // 100
        value = values[str(q)]
        if ((value > threshold and rank <= count - crossings) or
                (value < threshold and rank > count - crossings)):
            raise ValueError("percentile contradicts crossing count")


def validate(row, name):
    # Every arm carries the #165 receive stamps.
    saved.validate(row, name)
    count = row["replies"] + row["failed"] - 2 * progress.SLOTS
    if (row["sleeps"] != count or not 0 <= row["long"] <= row["pauses_at_least_100ms"] <= count):
        raise ValueError("wrong sleep count")
    retained = [m["sleep"][1] - m["sleep"][0] for m in row["misses"] if "sleep" in m]
    observed = sum(t >= LIMIT for t in retained)
    if (not observed <= row["long"] <= count - len(retained) + observed or
            any(round(t / progress.MS, 3) > row["sleep_ms"]["100"] for t in retained)):
        raise ValueError("missed sleep contradicts totals")
    percentiles(row["sleep_ms"], progress.PAUSE / progress.MS)
    percentiles(row["pause_ms"])
    if any(value > row["pause_ms"][q] for q, value in row["sleep_ms"].items()):
        raise ValueError("sleep exceeds enclosing pause")
    check_crossings(row["sleep_ms"], count, row["long"], LIMIT / progress.MS)
    if name.endswith("python"):
        if "kinds" in row or "longest" in row or any("native" in m for m in row["misses"]):
            raise ValueError("markers in baseline")
        return []
    kinds = row["kinds"]
    if (set(kinds) - {"native", "entry", "after", "short"} or
            any(type(n) is not int or n <= 0 for n in kinds.values()) or
            sum(kinds.values()) != count or count - kinds.get("short", 0) != row["long"]):
        raise ValueError("invalid crossing counts")
    for key in ("entry_ms", "overshoot_ms", "after_ms"):
        percentiles(row[key])
    # Native time is the requested 30 ms plus the observed overshoot.
    check_crossings(row["overshoot_ms"], count, kinds.get("native", 0),
                    (LIMIT - progress.PAUSE) / progress.MS)
    longest = row["longest"]
    samples = []
    for miss in row["misses"]:
        if miss["number"] > 1:
            sample = miss["native"]
            if [sample[0], sample[-1]] != miss["sleep"]:
                raise ValueError("wrong failed sleep")
            samples.append(sample)
        elif "native" in miss:
            raise ValueError("marker without sleep")
    if longest not in samples:
        samples.append(longest)
    if round((longest[-1] - longest[0]) / progress.MS, 3) != row["sleep_ms"]["100"]:
        raise ValueError("wrong longest sleep")
    for sample in samples:
        progress.timeline.ordered(row["before"][2], sample[0], sample[-1], row["after"][0])
        if sample[-1] - sample[0] > longest[-1] - longest[0]:
            raise ValueError("sleep exceeds maximum")
        for key, i in (("entry", 0), ("overshoot", 2), ("after", 3)):
            if round((sample[i + 1] - sample[i]) / progress.MS, 3) > row[key + "_ms"]["100"]:
                raise ValueError("component exceeds maximum")
    if Counter(map(kind, samples)) - Counter(kinds):
        raise ValueError("missing selected class")
    return samples


def prove(samples):
    lines = ["import Return"]
    for i, sample in enumerate(samples):
        kind(sample)
        lines.append(f"def row{i} := SleepReturn.checked " + " ".join(map(str, sample)) + " (by decide)" * 4)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        shutil.copy(HERE / "Return.lean", folder)
        (folder / "Replay.lean").write_text("\n".join(lines) + "\n")
        for name in ("Return", "Replay"):
            result = subprocess.run(["lean", "-o", name + ".olean", name + ".lean"], cwd=tmp,
                                    env=dict(os.environ, LEAN_PATH=tmp), timeout=120, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            if result.returncode or "sorry" in result.stdout:
                raise ValueError(result.stdout)


def replay(root):
    settings = json.loads((root / "builds.json").read_text())
    metadata(settings)
    losses, samples = [], []
    for name, case, arm in schedule():
        folder = root / name
        trace = json.loads((folder / "clients.json").read_text())
        row = trial(folder, settings, "apart", case)
        if trace["reader"] != "stamp" or row["client_cpu_ns"] != trace["client_cpu_ns"]:
            raise ValueError("wrong reader or CPU")
        row.update(name=name, throttles=trace["throttles"], before=trace["before"], after=trace["after"])
        row.update(receive.summary(list(receive.intervals(trace)), row["misses"]))
        collect(trace, arm, row)
        samples.extend(validate(row, name))
        print(json.dumps(row))
        if row["failed"]:
            losses.append(name)
    prove(samples)
    if losses:
        raise SystemExit("Lost replies in " + ", ".join(losses))
