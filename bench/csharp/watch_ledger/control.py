"""Count matched decisions at quiescence and challenge the existing dispatch probe."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from bench.csharp import dispatch
from .build import digest

KEYS = ("found batches direct cost budget pause limit drain local pool reads writes "
        "watches replaced returned sleeping wakes").split()
EXTRA = ["switch", "within", "pair"]
QUEUED = ("cost", "budget", "pause", "limit", "drain")


def parse(text):
    parts = text.split()
    names = KEYS if len(parts) == len(KEYS) else KEYS + EXTRA
    return dict(zip(names, map(int, parts), strict=True))


def check(row, initial=1):
    if set(row) not in (set(KEYS), set(KEYS + EXTRA)) or any(type(v) is not int or v < 0 for v in row.values()):
        raise ValueError("invalid counters")
    if row["watches"] != initial + row["replaced"] or row["returned"] != row["replaced"]:
        raise ValueError("watch turnover")
    if row["sleeping"] > row["replaced"] or row["replaced"] > row["batches"]:
        raise ValueError("takeover counts")
    if not 0 < row["batches"] <= row["found"] <= 256 * row["batches"] or row["wakes"] > row["batches"]:
        raise ValueError("batch counts")
    if row["cost"] + row["budget"] + row["batches"] > row["found"]:
        raise ValueError("ineligible first handoff")
    if "switch" in row:
        if not row["pair"] <= row["within"] <= row["switch"] <= min(row["cost"], row["direct"]):
            raise ValueError("switch counts")
        if row["switch"] == 0 and row["cost"]:
            raise ValueError("missing switch")
    if row["pool"] != sum(row[k] for k in QUEUED) or row["local"] != row["direct"]:
        raise ValueError("dispatch counts")
    if row["found"] != row["pool"] + row["local"] or row["found"] != row["reads"] + row["writes"]:
        raise ValueError("side counts")


def pins(root):
    return {file: digest(root / file) for file in ["Http11.dll", "Store.dll", "Store.runtimeconfig.json"]}


def verify(row):
    result = row["dispatch"]
    if (result["runtime"], result["phase"], result["wait"], result["probes"], result["complete"],
            result["pending"], result["window_ms"]) != ("single", "handler", "sync", 8, 8, 0, 2000):
        raise ValueError("blocked callback")
    if not result["observed_ms"] >= 2000:
        raise ValueError("short callback hold")
    counters = row["counters"]
    if counters["watches"] < 2:
        raise ValueError("no turnover witnessed")
    if not row["omit"]:
        check(counters)
        return
    if counters["replaced"] != 0:
        raise ValueError("unmodified observer")
    try:
        check(counters)
    except ValueError as failure:
        if str(failure) != "watch turnover":
            raise
    else:
        raise ValueError("missed altered observer")
    check(dict(counters, replaced=counters["watches"] - 1))


def run(root):
    for omit in (False, True):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "counts"
            with patch.dict(os.environ, COUNTERS=str(path), MISS_TAKEOVER=str(int(omit))):
                result = dispatch.measure(root / "Store.dll", "single", "handler", "sync", 8, 2000)
            row = dict(omit=omit, ids=pins(root), dispatch=result, counters=parse(path.read_text()))
            print(json.dumps(row, separators=(",", ":")), flush=True)
            verify(row)


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
