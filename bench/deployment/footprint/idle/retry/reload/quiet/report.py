"""Run the original retention checks with the reload measurements."""
from pathlib import Path
import sys

from ...quiet import report as retry

HERE = Path(__file__).parent


if __name__ == "__main__":
    live = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    rows = retry.prior.read(live or HERE)
    print("Current retry slot uses the reload variant.")
    status = retry.report(rows, live)
    original = retry.prior.read(retry.HERE)
    retry.check(original)
    retry.prior.require(rows[1]["library"] != original[1]["library"], "first retry DLL reused")
    print("Shortest pause in ns", min(p["samples"][-1]["elapsed_ns"] for r in rows for p in r["phases"]))
    raise SystemExit(status)
