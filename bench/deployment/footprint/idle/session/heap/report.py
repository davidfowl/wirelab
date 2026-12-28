"""Replay the frame census, retaining the zero-held-input target for idle peers."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from ....first_fill.writer.reconnect.frames import report as prior
from .capture import frames, schedule

HERE = Path(__file__).parent
stock_chain = prior.chain
SESSION_BYTES = 144
EXCHANGE_BYTES = 416


def chain(arm, split):
    calls = stock_chain("stock", split)
    if arm == "stock":
        return calls
    # Shallow continuation sizes observed on this JIT, not portable constants.
    result = []
    for name, size, nxt, count in calls:
        if name == "Session":
            size = SESSION_BYTES
        if name == "RequestLine":
            result.append(("ExchangeStep", EXCHANGE_BYTES, "Session", count))
            nxt = "ExchangeStep"
        result.append((name, size, nxt, count))
    return sorted(result)


def replay(rows, live=None):
    builds, missed = {}, []
    with patch.object(prior, "chain", chain):
        for row, case in zip(rows, schedule(), strict=True):
            held = prior.validate(row, case, builds)
            if held:
                missed.append((row["batch"], row["arm"], held))
    prior.require(len({lib for lib, _ in builds.values()}) == 2, "identical libraries")
    if live is not None:
        for arm, pair in builds.items():
            host = live / arm / "host"
            prior.require(pair == (frames.digest(host / "Http11.dll"), frames.digest(host / "Store.dll")),
                          "files differ from capture")
    return missed


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    rows = list(map(json.loads, ((root or HERE) / "frames.jsonl").read_text().splitlines()))
    misses = replay(rows, root)
    print(sum(r["checked"] for r in rows), "GETs checked")
    print("batch arm width frame_bytes wire_bytes managed_bytes PSS_KiB heaps")
    for r in rows:
        total = sum(f["Count"] * f["Size"] for f in r["frames"])
        print(r["batch"], r["arm"], r["width"], total, r["buffers"]["wire"]["bytes"],
              r["buffers"]["managedBytes"], r["pssKiB"], r["heaps"])
    print("Idle target", "FAIL" if misses else "PASS", "(batch, arm, pending nonempty reads)", misses)
    if misses:
        raise SystemExit(1)
