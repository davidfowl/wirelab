"""A fixed schedule on eight independent HTTP/1.1 connections, with one outstanding GET per lane."""
import asyncio
from collections import Counter
from dataclasses import dataclass, field
from math import ceil
from time import monotonic_ns

LANES = 8
SECOND = 1_000_000_000
REQUEST = b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n"


async def response(reader):
    # Only the two benchmark replies are legal here. Read through EOF on close.
    head = await reader.readuntil(b"\r\n\r\n")
    status, *lines = head[:-4].lower().split(b"\r\n")
    fields = {}
    for line in lines:
        key, value = line.split(b":", 1)
        if key in fields and key in (b"connection", b"content-length"):
            raise ValueError("duplicate framing")
        fields[key] = value.strip()
    if b"transfer-encoding" in fields or b"content-length" not in fields:
        raise ValueError("expected fixed length")
    closing = fields.get(b"connection") == b"close"
    if status.startswith(b"http/1.1 200 ") and fields[b"content-length"] == b"2":
        if await reader.readexactly(2) != b"ok":
            raise ValueError("wrong GET body")
        outcome = "success"
    elif status.startswith(b"http/1.1 503 ") and closing and fields[b"content-length"] == b"0":
        outcome = "refused"
    else:
        raise ValueError("unexpected response")
    if closing and await reader.read(1):
        raise ValueError("extra response bytes")
    return outcome, closing


@dataclass
class Bucket:
    phase: str
    offered: int
    outcomes: Counter = field(default_factory=Counter)
    errors: Counter = field(default_factory=Counter)
    served: list = field(default_factory=lambda: [0] * LANES)
    elapsed: list = field(default_factory=list)
    successful: list = field(default_factory=list)
    lag: list = field(default_factory=list)
    last_ns: int = 0

    def record(self, lane, result, due, started, ended):
        self.last_ns = max(self.last_ns, ended)
        self.outcomes[result] += 1
        self.lag.append(started - due)
        self.elapsed.append(ended - due)
        if result == "success":
            self.successful.append(ended - due)
            self.served[lane] += 1


def percentile(values):
    return round(sorted(values)[ceil(len(values) * .99) - 1] / 1000, 3) if values else None


def summary(buckets):
    outcomes = sum((item.outcomes for item in buckets), Counter())
    offered = sum(item.offered for item in buckets)
    errors = sum((item.errors for item in buckets), Counter())
    assigned = sum(outcomes[k] for k in ("success", "refused", "error", "skipped"))
    if assigned != offered or outcomes["error"] != sum(errors.values()):
        raise ValueError("unaccounted offers")
    return dict(offered=offered, successful=outcomes["success"], refused=outcomes["refused"],
                errors=dict(errors), skipped=outcomes["skipped"], reconnects=outcomes["reconnect"],
                closing_200=outcomes["closing"], min_lane=min(map(sum, zip(*(b.served for b in buckets)))),
                p99_us=percentile([x for b in buckets for x in b.elapsed]),
                success_p99_us=percentile([x for b in buckets for x in b.successful]),
                lag_p99_us=percentile([x for b in buckets for x in b.lag]))


async def drive(port, lane, start, buckets, period_ns, request=REQUEST):
    opened = False
    writer = None
    try:
        for index, bucket in enumerate(buckets):
            count = bucket.offered // LANES
            for n in range(count):
                # Stagger lanes. If blocked for a full lane interval, do not send a catch-up burst.
                due = start + index * period_ns + period_ns * (n * LANES + lane) // bucket.offered
                while (delay := due - monotonic_ns()) > 0:
                    await asyncio.sleep(delay / SECOND)
                started = monotonic_ns()
                if started - due >= period_ns // count:
                    bucket.outcomes["skipped"] += 1
                    continue
                try:
                    async with asyncio.timeout(1):
                        if writer is None:
                            reader, writer = await asyncio.open_connection("127.0.0.1", port)
                            bucket.outcomes["reconnect"] += int(opened)
                            opened = True
                        writer.write(request)
                        await writer.drain()
                        result, closing = await response(reader)
                        if closing and result == "success":
                            bucket.outcomes["closing"] += 1
                except (OSError, EOFError, ValueError, asyncio.LimitOverrunError) as exc:
                    bucket.errors[type(exc).__name__] += 1
                    result, closing = "error", True
                bucket.record(lane, result, due, started, monotonic_ns())
                if closing and writer is not None:
                    writer.close()
                    writer = None
    finally:
        if writer is not None:
            writer.close()
