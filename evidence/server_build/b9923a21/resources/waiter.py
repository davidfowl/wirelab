"""Check a direct waiter on the isolated archived C# origin. nginx stays idle."""
import asyncio
from importlib import import_module
from pathlib import Path
from time import monotonic_ns

from bench.soak import paced, run
from bench.soak.origin import CONNECTIONS, demand, outcomes, slots, sockets, waiter_clock
from bench.soak.origin.replay import SECOND

check = import_module("evidence.server_build.97696b55.resources.check")


def measure(pid, origin, _edge, row):
    # nginx caps traffic at 56 and can issue Continue itself. Only direct
    # requests can demonstrate that all 64 slots were occupied before release.
    row.update(delay_control=False, samples=[])

    def sample():
        identities = {}
        state = sockets.snapshot(pid, origin, socket_fds=identities)
        row["samples"].append(dict(state, socket_fds=identities, fds=len(list(Path(f"/proc/{pid}/fd").iterdir()))))

    sample()
    row["started_ns"] = monotonic_ns()
    try:
        asyncio.run(asyncio.wait_for(waiter_clock.capture(origin, row), paced.EXCHANGE_TIMEOUT))
    finally:
        row["ended_ns"] = monotonic_ns()
    sample()
    check.observe(pid, row)


def validate(row):
    if (row["server"] != "C#" or row["delay_control"] is not False or row["attempt_log"] or row["log_rows"]
            or row["heap_limit"] != run.HEAP_LIMIT or row["fd_limit"] != check.LIMIT
            or row["drained"] is not True or row["checked_after"] is not True):
        raise ValueError("wrong waiter configuration or incomplete drain")
    check.validate_group(row, [row])
    before, after = row["samples"]
    if (before["sockets"] != after["sockets"] or any(s["active"] or s["queued"] or s["pending_bytes"]
                                                     for s in (before, after))):
        raise ValueError("socket recovery")
    start, end = (demand.count(row, k) for k in ("started_ns", "ended_ns"))
    if not row["queues"]["samples"][0]["ended_ns"] <= start < end <= row["limits"][1]["began_ns"]:
        raise ValueError("unbracketed waiter")
    if row["connections"] != CONNECTIONS or row["occupied"] != CONNECTIONS:
        raise ValueError("expected a full origin")
    # Recompute both clocks. The independent half-close is diagnostic only.
    upload, head, get, dial, fin = (demand.count(row, k) for k in (
        "upload_ns", "get_head_ns", "get_ns", "dial_to_get_ns", "fin_observed_ns"))
    if (not 0 < head <= get or not upload or not fin or dial - get < slots.QUIET_SECONDS * SECOND
            or row["waiter_ns"] != max(upload, get) or dial - get + max(upload, get, fin) > end - start):
        raise ValueError("inconsistent waiter clocks")
    outcomes.validate("C#", row["outcomes"])
    waiter_clock.verify(row)


if __name__ == "__main__":
    parser = check.arguments(__doc__)
    args = parser.parse_args()
    if args.origin_group is None:
        parser.error("--origin-group is required")
    check.main(args, measure, validate)
