"""Replay both orders, including the original idle buffer target."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from ...session.heap import report as prior
from .capture import census

HERE = Path(__file__).parent
RETRY_FILL = 128


def replay(rows, live=None, name="retry", fill_bytes=RETRY_FILL):
    def chain(arm, split):
        return [(method, fill_bytes if arm == name and method == "Fill" else size, nxt, count)
                for method, size, nxt, count in prior.stock_chain("stock", split)]

    with patch.object(census, "ARMS", ("stock", name)), patch.object(prior, "chain", chain):
        return prior.replay(rows, live)


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    rows = list(map(json.loads, ((root or HERE) / "frames.jsonl").read_text().splitlines()))
    misses = replay(rows, root)
    print(sum(r["checked"] for r in rows), "GETs checked")
    print("batch arm width Fill_bytes frame_bytes wire_bytes managed_bytes PSS_KiB heaps")
    for r in rows:
        fill = next(f["Size"] for f in r["frames"] if f["Name"] == "Fill")
        total = sum(f["Size"] * f["Count"] for f in r["frames"])
        print(r["batch"], r["arm"], r["width"], fill, total, r["buffers"]["wire"]["bytes"],
              r["buffers"]["managedBytes"], r["pssKiB"], r["heaps"])
    print("Idle target", "FAIL" if misses else "PASS", "(batch, arm, pending nonempty reads)", misses)
    if misses:
        raise SystemExit(1)
