"""Replay 1 KiB paced budgets and account for each client at the original deadline."""
from fractions import Fraction
from itertools import combinations_with_replacement
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

from .. import report as budget
from ...first_fill import report as first
from ...first_fill.paced import report as paced
from ...first_fill.writer.growth.report import check_size
from ...report import require
from ...residency.pauses import pacing
from . import run

HERE = Path(__file__).parent
ARMS = ("stock", "combined2", "repeat", "nginx")
PEERS = first.PEERS


def partition(values, lag, span, peak, lanes):
    gate, queued, writing, waiting, done, behind = values
    require(all(type(x) is int and x >= 0 for x in values) and sum(values[:5]) == PEERS,
            "deadline partition")
    require(gate == (PEERS if lag > run.INTERVAL_NS else 0), "wave release")
    require((done < PEERS) == (lag + span > run.INTERVAL_NS), "wave completion")
    # A released, unfinished lane has only one first unchecked GET.
    # Every later GET on it must still be behind its predecessor.
    heads = queued - behind + writing + waiting
    require(behind <= queued and waiting <= peak and heads <= lanes
            and PEERS - done - gate <= heads * (PEERS // lanes), "sender progress")
    return done


def progress(row):
    misses = paced.check(row)
    lanes = row["senders"]
    complete = 0
    for values, lag, span, peak in zip(row["progress"], row["release_lag_ns"], row["wave_ns"],
                                      row["peak_waiters"], strict=True):
        complete += partition(values, lag, span, peak, lanes)
    for rank, time in zip((50, 99, 100), row["scheduled_us"], strict=True):
        # The archived percentile is rounded to 10 ns. Equality is ambiguous.
        limit = run.INTERVAL_NS / 1000
        require(time <= limit if complete * 100 >= row["checked"] * rank else time >= limit,
                "deadline rank")
    return misses


def validate(pins, rows, probe, seen=None):
    # Reuse the first-read trial's checks for the actual binaries, sockets,
    # order, memory and measured clocks. Its candidate label is 'inline'.
    names = {k.replace("combined/", "inline/").replace("/Http11.dll", "/jit/Http11.dll"): v
             for k, v in pins.items()}
    required = {"nginx", "client"} | {f"{variant}/{name}" for variant in ("stock", "combined")
                                       for name in ("Http11.dll", "Probe", "Store")}
    require(set(pins) == required, "build names")
    normalized = []
    for row, key in zip(rows, run.schedule(probe), strict=True):
        _, _, arm = key
        require((row["batch"], row["senders"], row["server"]) == key, "order")
        require(row["settings"] == ({"DOTNET_GCGen0MaxBudget": "0x200000"} if arm == "combined2" else {}),
                "runtime setting")
        check_size(row)
        progress(row)
        item = dict(row, server="inline" if arm == "combined2" else arm)
        if probe:
            budget.validate_probe(dict(arm=arm, config={k: int(v) for k, v in row["config"].items()},
                                       before=row["first"], after=row["last"]))
            item["config"] = {"GCConserveMem": row["config"]["GCConserveMem"]}
        normalized.append(item)
    first.check(names, normalized, probe, seen, nginx=True)


def read(root):
    pins, rows = first.read(root / "trials.jsonl")
    other, probes = first.read(root / "probe.jsonl")
    require(pins == other, "different artifacts")
    if root != HERE:
        require(pins == run.artifacts(root), "changed files")
    else:
        old = budget.read(budget.HERE)
        for stage in ("sampled", "combined-probe", "diagnostics"):
            for item in old[stage]:
                arm = budget.variant(item["arm"])
                if arm == "projected":
                    continue
                exe = "Probe" if item["probe"] else "Store"
                require(pins[f"{arm}/{exe}"] == item["hashes"]["Store"] and
                        pins[f"{arm}/Http11.dll"] == item["hashes"]["Http11.dll"], "reference build")
        original, _ = first.read(HERE.parents[1] / "first_fill/writer/growth/trials.jsonl")
        require(pins["nginx"] == original["nginx"], "nginx reference")
    seen = set()
    validate(pins, rows, False, seen)
    validate(pins, probes, True, seen)
    return rows, probes


def lean_buckets(classify=run.bucket):
    # Both classifiers test only ordering against D, including equality.
    # Exercise each ordered assignment of <, = and > to the four stamps.
    cases = [(1, *v) for v in combinations_with_replacement(range(3), 4)]
    source = "".join(" ".join(map(str, v)) + "\n" for v in cases)
    answers = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Deadline.lean"],
                                      text=True, input=source, timeout=90)
    require(list(map(int, answers.split())) == [classify(*v) for v in cases], "Lean deadline partition")
    print(len(cases), "deadline order classes matched Lean")


def vigil(rows):
    observations = [dict(r, arm=f'{r["server"]} {r["senders"]}') for r in rows]
    trace = pacing.render(observations, False).replace(
        "-- Native AOT diagnostic workload.", "-- Paced 1 KiB replies.")
    pacing.check_grid(trace)
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "pairs.trace"
        path.write_text(trace)
        output = subprocess.check_output(["vigil/bin/vigil", "judge", "vigil/models/pacing.vigil",
                                          path, "--unit", "ns"], text=True, timeout=120)
    count = sum(line.startswith("ok   ") for line in output.splitlines())
    require(count == (first.WAVES - 1) * len(rows) and "not judged" not in output, "Vigil coverage")
    print(count, "adjacent pairs matched Vigil")


def metrics(r):
    return [r["idle"]["Pss"], r["end"]["Pss"], r["cpu_ns"], r["client_cpu_ns"],
            Fraction(first.REQUESTS * 10**9, r["wall_ns"]),
            *(round(t * 100) for t in (r["release_us"][0], r["release_us"][1], r["exchange_us"][1],
                                       r["scheduled_us"][1], r["dispatch_us"][1]))]


def changes(triples):
    return [first.ratio(t) - 1 for t in triples]


def summarize(rows, probes):
    groups = []
    for senders in (4, PEERS):
        print("senders", senders)
        data = [[r for r in rows if r["senders"] == senders and r["server"] == arm] for arm in ARMS]
        print("late waves, short misses, longest streak, inherited lag %, throttled periods,",
              "unreleased / queued / writing / waiting / complete / behind")
        for arm, launches in zip(ARMS, data):
            totals = list(map(sum, zip(*(v for r in launches for v in r["progress"]), strict=True)))
            print(arm, *paced.delays(launches), sum(r["cgroup"]["nr_throttled"] for r in launches), *totals)
        refs = list(zip(data[1], data[3], strict=True))
        print("combined2 minus nginx end KiB", [a["end"]["Pss"] - b["end"]["Pss"] for a, b in refs])
        print("combined2 vs nginx paired CPU %",
              round(100 * median(a["cpu_ns"] / b["cpu_ns"] - 1 for a, b in refs), 2))
        pairs = list(zip(*data[:3], strict=True))
        records = [[r["cpu_ns"] for r in group] + [r["end"]["Pss"] for r in group] for group in pairs]
        groups.append(records)
        cpu, memory = first.decision(records)
        print("CPU passes", cpu, "end memory passes", memory)
        print(*ARMS, "paired %, max stock spread %, below nginx stock / combined2, paired round %")
        names = ("ready MiB", "end MiB", "CPU us", "client us", "GET/s", "release p50 ms",
                 "release p99 ms", "exchange p99 ms", "scheduled p99 ms", "dispatch p99 ms")
        scale = (1024, 1024, first.REQUESTS * 1000, first.REQUESTS * 1000, 1, *([100000] * 5))
        passed = cpu and memory
        for i, name in enumerate(names):
            cols = [[metrics(r)[i] for r in col] for col in data]
            triples = list(zip(*cols[:3], strict=True))
            deltas = changes(triples)
            effect = median(deltas)
            if i in (4, 5, 6, 7, 8):
                passed &= effect >= 0 if i == 4 else effect <= 0
            spread = max(200 * abs(a-b)/(a+b) for a, _, b in triples)
            print(name, *(round(float(median(col) / scale[i]), 3) for col in cols),
                  round(float(100 * effect), 3), round(float(spread), 2),
                  *(sum(a < b for a, b in zip(col, cols[-1])) for col in cols[:2]),
                  [round(float(100 * v), 2) for v in deltas])
        print("all paired checks pass", passed)
        for r in probes:
            if r["senders"] == senders:
                a, b = r["first"], r["last"]
                print("probe", r["batch"], r["server"], "B/GET",
                      round((b["allocated"]-a["allocated"]) / r["checked"], 2),
                      "collections", [j-i for i, j in zip(a["collections"], b["collections"])])
    first.verify(groups)


if __name__ == "__main__":
    rows, probes = read(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE)
    lean_buckets()
    paced.verify(rows + probes)
    vigil(rows)
    vigil(probes)
    summarize(rows, probes)
