"""Check host and listener clocks separately before comparing caller choices."""
from collections import Counter
import gzip
import json
from pathlib import Path
import re
from statistics import median
import subprocess
import sys
from unittest.mock import patch

from .capture import EXTRA, FILES, ORDER, p
from ..native.repeat.replay import decision, together

HERE = Path(__file__).parent
CLOCKS = ("invoke", "attempt", "front", "written", "reply", "from_call", "last")


def read(file):
    with gzip.open(file, "rt") if file.suffix == ".gz" else file.open() as stream:
        return list(map(json.loads, stream))


def check_cycle(t, arm, counter):
    sequence = [0, t["entry"], t["invoke"], t["setup"], t["pool"], t["publish"],
                t["published"], t["finish"], t["returned"]]
    if any(type(n) is not int for n in sequence) or sorted(sequence) != sequence:
        raise ValueError("caller order")
    if arm == "delay" and t["invoke"] - t["entry"] < 20_000_000:
        raise ValueError("missing delay")
    cpu, wait, elapsed = counter
    if any(type(n) is not int or n < 0 for n in counter) or not 0 < elapsed <= t["sent"] - t["receive"]:
        raise ValueError("reader accounting")
    t.update(from_call=t["reply"] - t["invoke"], reader_wait=wait,
             reader_cpu=cpu, overrun=cpu + wait > elapsed)


def check(records):
    pins = records[0]["hashes"]
    if set(pins) != set(FILES) or not all(re.fullmatch("[a-f0-9]{64}", h) for h in pins.values()):
        raise ValueError("invalid manifest")
    for record in records:
        if record["hashes"] != pins or len(record["batches"]) != 2:
            raise ValueError("changed build or batch count")
    seen = set()
    rows = [row for record in records for row in record["batches"]]
    with patch.object(p, "PHASES", p.PHASES + EXTRA):
        groups = list(p.checked(rows, ORDER, phases=True))
        for row, times in groups:
            arm = row["arm"]
            if row["caller"] != arm or len(row["warm"]) != p.WARMUPS:
                raise ValueError("wrong caller or warmup count")
            warm = [(p.sample(arm, row["queued"], values, True), counters)
                    for values, counters in row["warm"]]
            for t, counter in warm + list(zip(times, row["counters"], strict=True)):
                check_cycle(t, arm, counter)
                key = tuple(t[col] for col in row["columns"])
                if key in seen:
                    raise ValueError("duplicate cycle")
                seen.add(key)
    return groups


def comparisons(groups):
    for size in (1, 128):
        for reader in p.READERS:
            group = [(row, ts) for row, ts in groups if row["queued"] == size
                     and row["reader"] == reader and row["arm"] != "delay"]
            for i in range(0, len(group), 3):
                block = group[i:i + 3]
                candidate, = [ts for row, ts in block if row["arm"] == "worker"]
                a, b = [ts for row, ts in block if row["arm"] == "async"]
                yield size, reader, candidate, a, b


def decisions(groups):
    arguments, expected = [], []
    counts = Counter()
    cases, paired = [], []
    for size, reader, candidate, a, b in comparisons(groups):
        triples = {}
        for key in CLOCKS:
            triple = [median(t[key] for t in ts) for ts in (candidate, a, b)]
            triples[key] = triple
            arguments.append(",".join(map(str, triple)))
            result = decision(triple)
            counts[size, reader, key, result] += 1
            expected.append(str(result == "lower").lower())
        pairs = [(t["reply"], t["last"]) for t in candidate]
        paired.append(together(dict(triples, pairs=pairs)))
        cases.append(" ".join(map(str, [*triples["reply"][1:], *triples["last"][1:],
                                        *(v for pair in pairs for v in pair)])))
        if decision(triples["reply"]) == decision(triples["last"]) == "lower":
            counts[size, reader, "joint"] += 1
    proof = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                     HERE.parent / "native/repeat/Joint.lean"],
                                    input="\n".join(cases) + "\n", text=True)
    if list(map(int, proof.splitlines())) != paired:
        raise ValueError("Lean disagrees on paired cycles")
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      HERE.parent / "watch/Launch.lean", *arguments], text=True)
    if actual.splitlines() != expected:
        raise ValueError("Lean disagrees on strict reductions")
    return counts


def summary(groups):
    counts = decisions(groups)
    for size in (1, 128):
        for reader in p.READERS:
            for arm in ("async", "worker", "delay"):
                group = [(r, ts) for r, ts in groups if (r["queued"], r["reader"], r["arm"]) ==
                         (size, reader, arm)]
                if not group:
                    continue

                def us(key, index=12):
                    return round(median(sorted(t[key] for t in ts)[index] for _, ts in group) / 1000, 1)

                print(size, reader, arm, *(f"{k}={us(k)}" for k in CLOCKS), "reply95", us("reply", 23),
                      "wait", us("reader_wait"),
                      "before_host", sum(t["reply"] < t["returned"] for _, ts in group for t in ts),
                      "overruns", sum(t["overrun"] for _, ts in group for t in ts),
                      "server/client us, bytes per cycle",
                      round(median(r["processCpuMs"] for r, _ in group) * 1000 / p.CYCLES, 1),
                      round(median(r["clientCpuNs"] for r, _ in group) / 1000 / p.CYCLES, 1),
                      round(median(r["processAllocatedBytes"] for r, _ in group) / p.CYCLES))
            print(size, reader, "joint", counts[size, reader, "joint"])
            for key in CLOCKS:
                print(size, reader, key, *(counts[size, reader, key, outcome]
                                          for outcome in ("lower", "higher", "unclear")))


if __name__ == "__main__":
    for file in sys.argv[1:] or ["first.jsonl.gz", "review.jsonl.gz"]:
        print(file)
        summary(check(read(HERE / file)))
