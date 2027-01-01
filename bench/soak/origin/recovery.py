"""Observe the loaded origin before stopping nginx. Times are relative to the offer clock."""
import asyncio
from time import monotonic_ns

from .. import run
from . import demand, sockets
from .replay import SECOND

LIMIT_NS = 5 * SECOND
POLL_SECONDS = .02
BASELINE_SAMPLES = 5
MARK = b"?recovered"


def idle(sample):
    return (demand.count(sample, "sockets") > 0 and
            all(demand.count(sample, k) == 0 for k in ("queued", "active", "pending_bytes")))


async def baseline(pid, origin):
    # The TCP readiness check may still be leaving the listener. The kernel
    # drops its connection up to 2 ms before the server closes the descriptor,
    # so one idle sample can count a socket that the origin is about to close.
    async with asyncio.timeout(LIMIT_NS / SECOND):
        last, same = None, 0
        while same < BASELINE_SAMPLES:
            sample = sockets.snapshot(pid, origin)
            same = (same + 1 if sample == last else 1) if idle(sample) else 0
            last = sample
            if same < BASELINE_SAMPLES:
                await asyncio.sleep(POLL_SECONDS)
        return last


async def credit(origin):
    peer = run.Peer(origin)
    try:
        await peer.open()
        peer.writer.write(b"GET /free HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
        status, head = await peer.head()
        body = await peer.reader.read()
        if (status != 200 or not body.isdigit() or
                b"content-length: %d" % len(body) not in head.split(b"\r\n")):
            raise ValueError("incomplete credit reply")
        return int(body)
    finally:
        peer.close()


async def observe(traffic, seconds, pid, origin, row):
    def elapsed():
        return monotonic_ns() - traffic.start_ns

    cutoff = seconds * SECOND
    if elapsed() < cutoff:
        await asyncio.sleep((cutoff - elapsed()) / SECOND)
    row["tail_ns"] = elapsed()
    remaining = cutoff + LIMIT_NS - row["tail_ns"]
    if remaining <= 0:
        raise TimeoutError("no recovery time left")

    async with asyncio.timeout(remaining / SECOND):
        # No steady offer ordinal. The proxy must report one upstream 200
        # and the client checks the full marker on a fresh connection.
        peer = traffic.peer_type(traffic.port)
        try:
            await peer.get(b"/echo" + MARK, MARK)
            row["get_ns"] = elapsed()
        finally:
            peer.close()

        row["free"] = await credit(origin)
        row["credit_ns"] = elapsed()
        while True:
            sample = sockets.snapshot(pid, origin)
            row.setdefault("first", sample)
            row["last"] = sample
            row["observed_ns"] = elapsed()
            if idle(sample) and sample["sockets"] == row["baseline"]["sockets"]:
                return
            await asyncio.sleep(POLL_SECONDS)


def check(row, offers):
    """The cutoff is fixed by the offer duration, even if cleanup ran late."""
    cutoff = demand.count(offers, "seconds") * SECOND
    latest = max((t for lane in offers["lanes"] for turn in lane["turns"]
                  for t in turn[2:] if t is not None), default=0)
    tail = demand.count(row, "tail_ns")
    if tail < max(cutoff, latest):
        raise ValueError("traffic ended before its final turn")
    if "expired_ns" in row:
        if demand.count(row, "expired_ns") < max(tail, cutoff + LIMIT_NS):
            raise ValueError("premature timeout")
        return "recovery deadline expired"
    get, credit_at, observed = (demand.count(row, k) for k in ("get_ns", "credit_ns", "observed_ns"))
    if not tail <= get <= credit_at <= observed:
        raise ValueError("recovery does not follow the scheduled work")
    if not idle(row["baseline"]):
        raise ValueError("busy origin baseline")
    if (not idle(row["last"]) or row["last"]["sockets"] != row["baseline"]["sockets"] or
            demand.count(row, "free") != run.BUDGET):
        return "origin still occupied"
    if observed - cutoff > LIMIT_NS:
        return "recovery exceeded five seconds"
    return None
