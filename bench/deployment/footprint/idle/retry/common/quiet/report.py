"""Replay the common-wait measurements with the original retention gate."""
from pathlib import Path
import sys

from ...quiet import report as retry
from ...reload.quiet.report import HERE as RELOAD

HERE = Path(__file__).parent


def report(rows, live=None):
    retry.check(rows, live)
    for label, path in (("first retry", retry.HERE), ("reload", RELOAD)):
        earlier = retry.prior.read(path)
        retry.check(earlier)
        retry.prior.require(rows[1]["library"] != earlier[1]["library"], f"{label} DLL reused")
    print("Current retry slot uses the common wait.")
    print("Shortest pause in ns", min(p["samples"][-1]["elapsed_ns"] for r in rows for p in r["phases"]))
    return retry.report(rows, live)


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    raise SystemExit(report(retry.prior.read(root or HERE), root))
