"""Replay latency and resource use without extending the 500 ms window."""
import json
import lzma
from pathlib import Path
from statistics import median
import sys

from ...mixed.report import analyze, positive, require, split, p99
from ..report import sample
from .run import COUNT, ORDER, OWNERS, ROUNDS, WINDOW_NS, busy

EXCHANGES = (OWNERS + COUNT + 1) * ROUNDS


def check(b):
    require(b.keys() == {"arm", "notice", "stamps", "release", "ack", "drain",
                         "cpu", "allocated", "sample"}, "batch schema")
    require(positive(b["arm"], b["notice"], b["ack"], b["drain"], b["cpu"], b["allocated"]),
            "invalid counters")
    require(b["ack"] <= b["drain"], "owner verification before release response")
    sample(b["sample"], OWNERS)
    data = analyze(dict(window_ms=500, armed_ns=b["arm"], notice_ns=b["notice"],
                        release_ns=b["release"], stamps=b["stamps"]), 500)
    require(max(t for _, t in b["stamps"]) <= b["release"], "premature HTTP release")
    return data


def validate(row, mode):
    require(row.keys() == {"mode", "warm", "elapsed", "batches"} and row["mode"] == mode,
            "wrong host order")
    sample(row["warm"], OWNERS if mode == "eager" else 0)
    batches = row["batches"]
    require(len(batches) == ROUNDS and positive(row["elapsed"]), "incomplete trial")
    minimum = 0
    for b in batches:
        b["summary"] = check(b)
        minimum += b["arm"] + b["notice"] + 25_000_000 + b["release"] + b["drain"]
    require(row["elapsed"] >= minimum, "inconsistent host duration")
    return row


def read(stream):
    for line, mode in zip(stream, ORDER, strict=True):
        yield validate(json.loads(line), mode)


def show(row):
    batches = row["batches"]
    print(row["mode"], "seconds", round(row["elapsed"] / 1e9, 3),
          "exchanges/s", round(EXCHANGES * 1e9 / row["elapsed"], 1),
          "CPU us/exchange", round(sum(b["cpu"] for b in batches) / EXCHANGES / 1000, 2),
          "allocated B/exchange", round(sum(b["allocated"] for b in batches) / EXCHANGES, 2))
    for code in (200, 503):
        selected = [(stamp[1], parts) for turn, b in enumerate(batches, 1)
                    for i, (stamp, parts) in enumerate(zip(b["stamps"], split(b["stamps"], WINDOW_NS),
                                                          strict=True))
                    if busy(i, turn) == (code == 503)]
        print(code, "misses", sum(t > WINDOW_NS for t, _ in selected), "/", len(selected),
              "p99 ms backlog dispatch reply total",
              *(round(p99([parts[k] for _, parts in selected]) / 1e6, 3) for k in range(4)))
    print("misses by stage (queued, unsent, pending)",
          *(sum(b["summary"][k] for b in batches) for k in ("queued", "unsent", "pending")))
    print("PSS MiB warm / first / last", *(round(s["pss"] / 2**20, 3)
          for s in (row["warm"], batches[0]["sample"], batches[-1]["sample"])))
    print("full ms first / later median", round(batches[0]["arm"] / 1e6, 3),
          round(median(b["arm"] for b in batches[1:]) / 1e6, 3))
    print("slowest ms HTTP release / all owners verified",
          *(round(max(b[k] for b in batches) / 1e6, 3) for k in ("ack", "drain")))


if __name__ == "__main__":
    path = Path(sys.argv[1])
    with (lzma.open if path.suffix == ".xz" else open)(path, "rt") as stream:
        for row in read(stream):
            if sys.argv[2:] == ["--trace"]:
                from ...mixed.trace import export_batch
                for b in row["batches"]:
                    export_batch(WINDOW_NS, b["stamps"], b["summary"])
            else:
                show(row)
