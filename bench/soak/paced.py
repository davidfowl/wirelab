"""Mixed soak with an independent offer clock for each steady HTTP/1.1 client."""
import argparse
import asyncio
import json
from math import ceil
from pathlib import Path
from time import monotonic_ns

from . import run

SECOND = 1_000_000_000
EXCHANGE_TIMEOUT = 10  # Driver guard, in seconds. Keep the soak's separate small-GET limit.
COUNTS = ("scheduled", "attempted", "checked", "refused", "failed", "skipped", "unattempted")
SIZES = (0, 1, 16384, 16385, 1_000_000)


async def lane(start_ns, rate, index, count, send, *, clock=monotonic_ns, sleep=asyncio.sleep):
    """One outstanding exchange. Never move a due time to compensate for a slow reply."""
    row = dict.fromkeys(COUNTS, 0)
    row.update(scheduled=count, lag_ns=[], due_ns=[], turns=[])
    end = start_ns + count * run.STEADY * SECOND // rate
    for n in range(count):
        ordinal = n * run.STEADY + index
        due = start_ns + ordinal * SECOND // rate
        expires = min(end, start_ns + (ordinal + run.STEADY) * SECOND // rate)
        while (now := clock()) < due:
            await sleep((due - now) / SECOND)
        if now >= expires:
            row["turns"].append([ordinal, "skipped", now - start_ns, None])
            row["skipped"] += 1
            continue
        row["attempted"] += 1
        row["lag_ns"].append(now - due)
        try:
            await send(n)
        except run.Refused:
            row["turns"].append([ordinal, "refused", now - start_ns, clock() - start_ns])
            row["refused"] += 1
        except (AssertionError, OSError, EOFError, ValueError, asyncio.LimitOverrunError) as error:
            row["turns"].append([ordinal, "failed", now - start_ns, clock() - start_ns])
            row["turns"].extend([later * run.STEADY + index, "unattempted", None, None]
                                for later in range(n + 1, count))
            row.update(failed=1, unattempted=count - n - 1, failure=type(error).__name__)
            break
        else:
            finish = clock()
            row["turns"].append([ordinal, "checked", now - start_ns, finish - start_ns])
            row["checked"] += 1
            row["due_ns"].append(finish - due)
    return row


def p99(values):
    return sorted(values)[ceil(len(values) * .99) - 1] if values else None


def summarize(rows, expected):
    if len(rows) != run.STEADY:
        raise ValueError("missing steady lane")
    for r in rows:
        if (r["scheduled"] != expected or min(r[k] for k in COUNTS) < 0 or
                expected != r["attempted"] + r["skipped"] + r["unattempted"] or
                r["attempted"] != r["checked"] + r["failed"] + r["refused"] or
                len(r["lag_ns"]) != r["attempted"] or len(r["due_ns"]) != r["checked"]):
            raise ValueError("inconsistent offer accounting")
    summary = {key: sum(r[key] for r in rows) for key in COUNTS}
    return dict(summary, start_lag_p99_ns=p99([t for r in rows for t in r["lag_ns"]]),
                due_to_check_p99_ns=p99([t for r in rows for t in r["due_ns"]]),
                lanes=[{k: v for k, v in row.items() if k not in ("lag_ns", "due_ns")} for row in rows])


class Paced(run.Traffic):
    peer_type = run.Peer

    def __init__(self, port, seed, rate, record):
        super().__init__(port, seed)
        self.period, self.rate, self.record = seed, rate, record

    async def run(self, seconds, *, start_ns=None):
        if self.rate <= 0 or self.rate % run.STEADY or seconds <= 0:
            raise ValueError("use a positive rate divisible by the number of lanes and positive seconds")
        if start_ns is not None and (type(start_ns) is not int or start_ns <= 0):
            raise ValueError("use a positive monotonic start in nanoseconds")
        self.count = self.rate * seconds // run.STEADY
        self.rows = [None] * run.STEADY
        self.indices = iter(range(run.STEADY))
        # #488. Late startup consumes the scheduled window. Shifting it
        # would hide missed turns and charge CPU to the wrong period.
        self.start_ns = monotonic_ns() if start_ns is None else start_ns
        while (ready_ns := monotonic_ns()) < self.start_ns:
            await asyncio.sleep((self.start_ns - ready_ns) / SECOND)
        await super().run_until((self.start_ns + seconds * SECOND) / SECOND)
        result = summarize(self.rows, self.count)
        self.record(dict(period=self.period, rate=self.rate, seconds=seconds,
                         start_ns=self.start_ns, ready_ns=ready_ns, **result))
        if result["skipped"]:
            self.errors.append("missed scheduled steady offers")
        # Keep the accounting above even when the ordinary reporter would
        # have no sample from which to compute a latency.
        if not self.small:
            raise ValueError("no checked small GET")

    async def exchange(self, peer, index, n):
        # Each sweep of 20 includes 14 small GETs, 3 downloads and 3
        # uploads. Rotate ownership independently of completion order.
        choice = (index + n + self.period) % run.STEADY
        async with asyncio.timeout(EXCHANGE_TIMEOUT):
            if choice < 14:
                mark = b"?%d-%d-%d" % (self.period, index, n)
                start = monotonic_ns()
                await peer.get(b"/echo" + mark, mark)
                self.small.append((monotonic_ns() - start) / SECOND)
            elif choice < 17:
                size = SIZES[(n + choice) % len(SIZES)]
                await peer.get(b"/bytes/%d" % size, run.PATTERN[:size])
            else:
                payload = run.UPLOADS[(n + choice) % len(run.UPLOADS)]
                await peer.upload(*payload, bool(n % 2))

    async def steady(self, until):
        index = next(self.indices)
        peer = self.peer_type(self.port)

        async def send(n):
            await self.exchange(peer, index, n)

        try:
            row = await lane(self.start_ns, self.rate, index, self.count, send)
            self.rows[index] = row
            self.completed.append(row["checked"])
            self.served += row["checked"]
            self.refused += row["refused"]
            if row["failed"]:
                self.errors.append(f"lane {index}: {row['failure']}")
        finally:
            peer.close()


def measure(server, rate, seconds, periods, output):
    if min(rate, seconds, periods) <= 0 or rate % run.STEADY:
        raise ValueError("require positive periods, seconds and a rate divisible by 20")
    with output.open("x") as stream:
        def record(row):
            print(json.dumps(row), file=stream, flush=True)

        def factory(port, seed):
            return Paced(port, seed, rate, lambda row: record({"server": server, "offers": row}))

        rows, missed = run.soak(server, periods, seconds, lambda row: record({"recovery": row}),
                                resources=True, traffic_factory=factory)
        record(dict(server=server, periods=len(rows), missed=len(missed)))
        for reason in missed:
            print(reason)
    return int(bool(missed) or len(rows) != periods)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", choices=run.SERVERS)
    parser.add_argument("--rate", type=int, required=True, help="steady requests per second across 20 lanes")
    parser.add_argument("--seconds", type=int, required=True)
    parser.add_argument("--periods", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raise SystemExit(measure(args.server, args.rate, args.seconds, args.periods, args.output))
