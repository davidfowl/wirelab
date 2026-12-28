"""Replay the same reader, duration, control and zero-retention checks."""
from pathlib import Path
import sys

from ...duration import report as prior

HERE = Path(__file__).parent


def check(rows, live=None):
    # The original checker names the ten measured launches "stock".
    # Preserve that slot without accepting stock labels in this archive.
    for row in rows:
        arm = row["arm"]
        prior.require(arm in ("control", "retry"), "unexpected build")
        if live is not None:
            for name, dll in (("library", "Http11.dll"), ("host", "Store.dll")):
                prior.require(row[name] == prior.digest(live / arm / dll), "binary mismatch")
    prior.check([dict(r, arm="stock") if r["arm"] == "retry" else r for r in rows])


def show(rows, arm):
    counts = prior.counts(rows, arm)
    totals = list(map(sum, zip(*counts, strict=True)))
    print(arm, "retained after each GET sweep", totals, "of", len(counts)*prior.N, "per sweep")
    print("per launch", counts)
    return any(totals)


def summarize(rows, label, arm):
    print(label, sum(r["checked"] for r in rows), "checked GETs including controls")
    show(rows, "control")
    failed = show(rows, arm)
    print(arm, "idle zero-retention target", "FAIL" if failed else "PASS")
    return int(failed)


def report(rows, live=None):
    check(rows, live)
    historical = prior.read(prior.HERE)
    prior.check(historical)
    summarize(historical, "historical", "stock")
    return summarize(rows, "current", "retry")


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    raise SystemExit(report(prior.read(root or HERE), root))
