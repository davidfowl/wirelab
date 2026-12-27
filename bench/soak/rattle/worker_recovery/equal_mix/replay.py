"""Verify completed work, aggregate bytes, credit, clocks and cold recovery."""
import argparse
from functools import partial
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..paired_pages import replay as prior
from ..report import require
from .capture import ARMS, PINS, PLAN, counts

cold = prior.gate.cold
quiet = prior.gate.quiet
HERE = Path(__file__).parent
FIXED = quiet.active("fixed")


def extra():
    # Count by type rather than walking the driver's schedule. Each
    # serial has 14 echo clients and each client has 70 echo serials.
    def get(path):
        return len(b"GET " + path + b" HTTP/1.1\r\nHost: a\r\n\r\n")

    echoes = (1400 * get(b"/echo?-") + 70 * sum(len(str(i)) for i in range(20))
              + 14 * sum(len(str(i)) for i in range(2, 102)))
    downloads = 100 * sum(get(b"/bytes/%d" % n) for n in (0, 16385, 1_000_000))
    head = len(b"POST /sum HTTP/1.1\r\nHost: a\r\nExpect: 100-continue\r\n")
    posts = 0
    for size in (1, 65536, 300000):
        length = len(b"Content-Length: %d\r\n\r\n" % size)
        chunks = len(b"Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n")
        for left in range(size, 0, -40000):
            chunks += len(b"%x\r\n\r\n" % min(left, 40000))
        posts += 50 * (2 * (head + size) + length + chunks)
    return echoes, downloads, posts


def active(work):
    require(work == "equal", "unexpected request plan")
    return FIXED + sum(extra())


def block(order, flags, reverse):
    # Supply the new, stricter count rule only for this workload.
    check = partial(cold.bursts, check_counts=counts)
    with (patch.object(cold, "PLAN", PLAN), patch.object(cold, "bursts", check),
          patch.object(prior, "ARMS", ARMS), patch.object(prior, "PINS", PINS)):
        return prior.block(order, flags, "inherit", reverse)


def bounded(points):
    data = list(points)
    checks = [1 <= quiet.polls(*point) <= 17 for point in data]
    args = [f"{seen},{planned}" for seen, planned, _ in data]
    command = ["lean", "-DwarningAsError=true", "--run", HERE / "Polls.lean"]
    lines = subprocess.check_output([*command, *args], text=True, timeout=90).splitlines()
    require(lines == [str(ok).lower() for ok in checks], "Lean poll bounds")
    require(all(checks), "more than seventeen quiet polls")


def verify(root):
    orders, rows = [], []
    for reverse, name in ((False, "first"), (True, "review")):
        path = root / name
        order = cold.load(path / "inherit")
        flags = cold.records(path / "inherit.jsonl")
        rows.extend(dict(series=name, **row) for row in block(order, flags, reverse))
        orders.append(order)
    cold.prove(orders)
    with patch.object(quiet, "active", active):
        quiet.prove(orders)
        bounded(point for _, _, cuts in orders for point in quiet.points(cuts))
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    rows = verify(parser.parse_args().folder)
    print("active request bytes per period", active("equal"), "added", *extra())
    print(*rows[0])
    for row in rows:
        print(*row.values())
    misses = sum(map(prior.failed, rows))
    print(misses, "of", len(rows), "starts missed")
    raise SystemExit(int(misses > 0))
