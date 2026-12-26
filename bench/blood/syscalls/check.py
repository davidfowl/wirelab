"""Replay the observed rankings. No servers, timer or tracing required."""
import csv
from decimal import Decimal
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from statistics import median
import subprocess
import tempfile

from .run import CASES_TO_TRACE, ENGINES, REQUESTS

HERE = Path(__file__).parent


def batches(rows, pauses):
    calls = {}
    for row in rows:
        key = row["pause_ms"], row["case"], row["server"], row["repeat"]
        assert key not in calls and row["requests"] == REQUESTS, key
        entries = row["calls"]
        assert all(type(n) is int and n > 0 for n in entries.values()), key
        assert sum(entries.get(name, 0) for name in ("sendto", "sendmsg", "sendfile")) == REQUESTS, key
        # Observed output paths on these builds. A later run can split writes.
        if row["server"] == "nginx x4":
            assert entries["sendfile"] == entries["writev"] == REQUESTS, key
        elif row["server"] == "Blood" and row["case"] != "64 KiB":
            assert entries["sendto"] == REQUESTS, key
        else:
            assert entries["sendmsg"] == REQUESTS, key
        calls[key] = sum(entries.values())
    assert set(calls) == set(product(pauses, CASES_TO_TRACE, ENGINES, range(1, 4)))
    return calls


def historical():
    # Integer hundredths of a microsecond, exactly as reported in the CSV.
    cpu = {}
    trials = HERE.parents[1] / "scale/trials.csv"
    expected = "bbaf99b1ff2bb1951bef0e387f4443295dccda7c0b236fefbe2a2c0ea0f95fdd"
    assert sha256(trials.read_bytes()).hexdigest() == expected, "use the ee8cca7b trials"
    with trials.open() as data:
        for row in csv.DictReader(data):
            if row["case"] in CASES_TO_TRACE and row["server"] in ENGINES:
                key = row["case"], row["server"], int(row["trial"])
                value = Decimal(row["cpu_us_per_request"]) * 100
                assert key not in cpu and value == int(value) and value > 0, key
                cpu[key] = int(value)
    assert set(cpu) == set(product(CASES_TO_TRACE, ENGINES, range(1, 11)))
    return cpu


def main():
    def load(filename, pauses):
        return batches(map(json.loads, (HERE / filename).read_text().splitlines()), pauses)

    first = load("counts.jsonl", (0, 250))
    repeat = load("review.jsonl", (250,))
    cpu = historical()
    proof = (HERE / "Order.lean").read_text()
    runs = (("immediate", first, 0), ("paused", first, 250), ("repeat", repeat, 250))
    for (label, calls, pause), case in product(runs, CASES_TO_TRACE):
        samples = {}
        times = {}
        for engine in ENGINES:
            samples[engine] = [calls[pause, case, engine, i] for i in range(1, 4)]
            times[engine] = [cpu[case, engine, i] for i in range(1, 11)]
            print(label, case, engine, samples[engine], median(samples[engine]) / REQUESTS,
                  median(times[engine]) / 100)
        assert all(a < b for a, b in zip(samples["Blood"], samples["nginx x4"], strict=True))
        for other in ("nginx x4", "Rattle"):
            # In two series the 100-open Rattle comparison goes the other way.
            if label != "paused" and case == "100 open" and other == "Rattle":
                assert median(samples["Blood"]) > median(samples[other])
                continue
            proof += (f"\nexample : ¬fits {samples['Blood']} {samples[other]} "
                      f"{times['Blood']} {times[other]} := reversal _ _ _ _ (by decide) (by decide)\n")
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "Replay.lean"
        path.write_text(proof)
        subprocess.run(["lean", path], check=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    main()
