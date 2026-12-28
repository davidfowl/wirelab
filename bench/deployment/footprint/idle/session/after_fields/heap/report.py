"""Check the same slots, chains, buffer leases and zero-retention target."""
import json
from pathlib import Path
import sys
from unittest.mock import patch

from ...heap import report as census

HERE = Path(__file__).parent
SESSION_BYTES = 360  # Observed shallow size on this JIT.


def chain(arm, split):
    # Neither the idle wait nor the first G has reached the new helper.
    return [(name, SESSION_BYTES if arm == "step" and name == "Session" else size, nxt, count)
            for name, size, nxt, count in census.stock_chain("stock", split)]


def replay(rows, live=None):
    with patch.object(census, "chain", chain):
        return census.replay(rows, live)


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    rows = list(map(json.loads, ((root or HERE) / "frames.jsonl").read_text().splitlines()))
    misses = replay(rows, root)
    print(sum(r["checked"] for r in rows), "GETs checked")
    print("batch arm width frame_bytes wire_bytes managed_bytes PSS_KiB heaps")
    for row in rows:
        total = sum(f["Size"] * f["Count"] for f in row["frames"])
        print(row["batch"], row["arm"], row["width"], total, row["buffers"]["wire"]["bytes"],
              row["buffers"]["managedBytes"], row["pssKiB"], row["heaps"])
    print("Idle target", "FAIL" if misses else "PASS", "(batch, arm, pending nonempty reads)", misses)
    if misses:
        raise SystemExit(1)
