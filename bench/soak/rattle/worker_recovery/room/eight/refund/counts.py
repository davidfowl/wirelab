"""Check the eight-worker native diagnostic without a second settle request."""
import asyncio
from pathlib import Path
import subprocess

from bench.soak import run
from ....report import require
from ....resident.measure import SLOTS, WAVES
from ....turnover.measure import PLAN

ARMS = ("keep", "trim")
FIELDS = ("collected", "bytes", "slots", "refunded", "last", "released")


def parse(body):
    values = body.split()
    require(all(v.isdigit() for v in values), "invalid refund counters")
    columns = ["trim"] + [f"{k}_{i}" for i in range(SLOTS) for k in FIELDS]
    return dict(zip(columns, map(int, values), strict=True))


async def totals(port):
    peer = run.Peer(port)
    try:
        async with asyncio.timeout(5):
            await peer.open()
            peer.writer.write(b"GET /totals HTTP/1.1\r\nHost: a\r\nConnection: close\r\n\r\n")
            status, head = await peer.head()
            require(status == 200, "missing refund totals")
            length = int(head.split(b"content-length: ")[1].split(b"\r\n")[0])
            body = await peer.reader.read()
            require(len(body) == length, "truncated refund totals")
            return parse(body)
    finally:
        peer.close()


def check(rows, mode, work):
    # Each worker must wait for its body before it can handle another
    # request. All eight have granted before any one body can arrive.
    require(mode in ARMS and (work in PLAN or work == "tiny") and rows, "invalid refund trial")
    require(run.BUDGET == SLOTS * run.LARGEST == 32 << 20 and SLOTS == 8, "refund budget")
    size = 1 if work == "tiny" else run.LARGEST
    slots = 8 if size == 1 else size
    trim = mode == "trim"
    last = [0] * SLOTS
    for period, row in enumerate(rows, 1):
        require(all(f"{k}_{i}" in row for i in range(SLOTS) for k in FIELDS), "missing counter")
        require(row.get("trim") == int(trim), "wrong release mode")
        n = WAVES * period
        for i in range(SLOTS):
            count, copied, capacity, returned, final, calls = (row[f"{k}_{i}"] for k in FIELDS)
            require(count == returned == n and copied == size * n, "worker collection or refund")
            require(capacity == slots * n, "final capacity")
            require(0 <= final - last[i] <= WAVES, "worker final refunds")
            require(calls == (final if trim and size == run.LARGEST else 0), "release count")
            last[i] = final
        require(sum(last) == n, "expected one final refund per wave")


def check_lean():
    for size in (1, run.LARGEST):
        out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                       Path(__file__).with_name("Refund.lean"), str(SLOTS),
                                       str(run.LARGEST), str(size), str(run.LARGEST)], text=True)
        require(out.strip() == f"{run.BUDGET} {int(size == run.LARGEST)}", "refund bound")
