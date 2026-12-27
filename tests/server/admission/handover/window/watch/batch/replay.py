"""Check the client observations separately from the diagnostic watch turns."""
from pathlib import Path
import subprocess
import sys

from ....clock.replay import ordered, require
from ..replay import check_run, read
from ..run import passed
from . import controls, run, trace

HERE = Path(__file__).parent


def sockets(row, slots, waiting):
    require((row["slots"], row["waiting"]) == (slots, waiting), "wrong load")
    require(row["warm_ns"] > 0 and row["idle_ns"] >= 300_000_000, "missing warmup")
    stamps = row["stamps"]
    require(len(stamps) == waiting, "missing arrival")
    # All the arrivals are sent before this client starts verifying replies.
    ordered([*(n for begin, sent, _ in stamps for n in (begin, sent)),
             *sorted(end for _, _, end in stamps)])
    for begin, sent, end in stamps:
        require(begin < sent < end and end - begin < 1_000_000_000, "admission deadline")
    closed = row["closed"]
    require(closed == list(range(len(closed))) and waiting <= len(closed) <= slots,
            "wrong set of closed clients")
    require(row["reused"] == slots - len(closed) + waiting, "missing survivor or newcomer")
    require(len(row["pss_kib"]) == 2 and min(row["pss_kib"]) > 0 and row["peak_kib"] > 0
            and (row["server_ns"] > 0 if waiting else row["server_ns"] >= 0), "missing cost")


def turns(row):
    remaining = row["waiting"]
    previous = 0
    for turn in row["turns"]:
        stamp, e, filled = turn["stamp"], turn["eligible"], turn["filled"]
        require(stamp > previous and 0 < e <= row["slots"], "invalid scan")
        previous = stamp
        require(filled and all(type(v) is int and v == 1 for v in filled), "vacancy left open")
        require(remaining >= len(filled), "more closures than demand")
        yield e, remaining, len(filled), turn["budget"]
        remaining -= len(filled)
    require(remaining == 0 and len(row["closed"]) == row["waiting"], "turn and socket counts differ")


def lean(samples, limit=32):
    args = [str(n) for e, q, closed, _ in samples for n in (e, q, closed)]
    cmd = ["lean", "-DwarningAsError=true", "--run", HERE / "Batch.lean", str(limit), *args]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    for line, (_, _, closed, budget) in zip(result.stdout.splitlines(), samples, strict=True):
        require(line == f"{budget} {closed}", "turn budget disagrees with Lean")


def series(path, builds, wide):
    rows = read(path / ("wide.jsonl" if wide else "runs.jsonl"))
    for row, point in zip(rows, run.schedule(wide), strict=True):
        block, slots, waiting, name = point
        require((row["block"], row["policy"]) == (block, name), "launch order")
        digest = row["sha256"]
        require(len(bytes.fromhex(digest)) == 32 and builds.setdefault(name, digest) == digest, "changed build")
        sockets(row, slots, waiting)
        if name in ("refill", "wide"):
            require(len(row["closed"]) == waiting, "excess retirements")
    name = "wide" if wide else "refill"
    files = ("wide-controls.jsonl",) if wide else ("controls.jsonl", "again.jsonl")
    for file in files:
        for row, point in zip(read(path / file), controls.schedule(name), strict=True):
            check_run(row, point, builds)
            require(passed(row["case"], row), "eight-slot regression")
    samples = []
    events = "wide-trace.jsonl" if wide else "turns.jsonl"
    for row, point in zip(read(path / events), trace.CASES, strict=True):
        digest = row["sha256"]
        require(len(bytes.fromhex(digest)) == 32 and builds.setdefault(events, digest) == digest,
                "different diagnostic build")
        sockets(row, *point)
        samples.extend(turns(row))
    lean(samples, 64 if wide else 32)
    return rows, samples


def review(path):
    builds = {}
    first = series(path, builds, False)
    second = series(path, builds, True)
    require(len(set(builds.values())) == 6, "need six distinct binaries")
    return first, second


def report(rows, policies):
    for name in policies:
        group = [r for r in rows if r["policy"] == name]
        print(name, "queued", sum(r["waiting"] for r in group), "closed", sum(len(r["closed"]) for r in group),
              "checked replies", sum(r["slots"] + r["waiting"] + r["reused"] for r in group))
        full = [r for r in group if r["slots"] == 512 and r["waiting"]]
        pss = [r["pss_kib"][1] for r in full]
        print("512 slots, CPU µs/arrival", round(sum(r["server_ns"] for r in full)
              / sum(r["waiting"] for r in full) / 1000, 2), "post-burst PSS KiB", min(pss), max(pss))
        for r in full:
            print("order", r["block"], "waiting", r["waiting"], "closed", len(r["closed"]),
                  "ms last send / last check / worst individual",
                  *(round(n / 1e6, 2) for n in (r["stamps"][-1][1], max(t for _, _, t in r["stamps"]),
                                                 max(t - b for b, _, t in r["stamps"]))))


if __name__ == "__main__":
    results = review(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE)
    for (rows, samples), policies in zip(results, (run.POLICIES, run.WIDE), strict=True):
        print(len(samples), "watch turns checked against Lean")
        report(rows, policies)
