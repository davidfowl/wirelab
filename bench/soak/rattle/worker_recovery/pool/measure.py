"""Sample ordinary and pooled native Rattle builds on the same six workloads (#257)."""
import argparse
from pathlib import Path

from ..burst.measure import compare
from ..compare import WORKLOADS
from ..fixed_length.measure import CASES, ClientClock, Echo

ORDER = ("baseline", "pool", "pool", "baseline")
# Preserve the GET-only control's 320 connections per wave. Repeat on the
# same process so that it gets the same growth check as the upload controls.
PLAN = dict(CASES, reconnect=(WORKLOADS["reconnect"][0], CASES["fixed"][1], WORKLOADS["reconnect"][2]))


class Empty(Echo):
    """Same full chunked grant. Send the terminator with no data chunk."""
    payload = b""
    total = 0


SMALL = {"echo": PLAN["echo"], "empty": (Empty, *PLAN["echo"][1:])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("pool", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--small", action="store_true", help="pair one-byte and empty chunked uploads")
    args = parser.parse_args()
    raise SystemExit(compare({"baseline": args.baseline, "pool": args.pool}, args.output,
                             work=SMALL if args.small else PLAN, order=ORDER, observe=lambda: ClientClock(sampled=True)))
