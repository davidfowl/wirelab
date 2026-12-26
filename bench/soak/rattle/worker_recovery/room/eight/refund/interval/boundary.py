"""Observe full refund eight separately from the earlier seven."""
import argparse
from pathlib import Path
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle import routes
from .....burst.measure import Chunks
from .....report import require
from .....turnover.measure import payloads
from .measure import SLOTS, counts
from .replay import digest_pins


def expected(build, full, tiny, restored):
    calls = int(restored or (build == "interval" and full == SLOTS))
    return (full + tiny, full * run.LARGEST + tiny, full * run.LARGEST + 8 * tiny,
            full + tiny, int(restored), calls)


async def sequence(port, build):
    initial = await counts.totals(port)
    require(initial["trim"] == 1, "disabled cleanup")
    held, peer = run.Peer(port), run.Peer(port)
    driver = Chunks(port, 0)

    async def observe(full, tiny, restored=False):
        free = run.BUDGET if restored else run.BUDGET - run.LARGEST
        await peer.get(b"/free", str(free).encode())
        row = await counts.totals(port)
        actual = tuple(sum(row[k] - initial[k] for k in row if k.startswith(field + "_"))
                       for field in counts.FIELDS)
        print(build, free, *actual)
        require(actual == expected(build, full, tiny, restored), "wrong serial refund or call")

    try:
        await driver.reserve(held)
        await observe(0, 0)
        for full in range(1, SLOTS + 1):
            await peer.upload(*payloads()[(full - 1) % 3], full % 2 == 0)
            await observe(full, int(full > 3))
            if full == 3:
                await peer.upload(*payloads(1)[1], True)
                await observe(full, 1)
        driver.payload, driver.total = payloads(1)[0]
        await driver.finish(held)
        await held.get(b"/echo?serial", b"?serial")
        await observe(SLOTS, 2, True)
    finally:
        held.close()
        peer.close()


def check(app, build, pin):
    basic = routes.routes

    async def extended(port, child):
        await basic(port, child)
        await sequence(port, build)

    with (patch.dict(run.SERVERS, Rattle=[str(app.resolve()), "trim"]),
          patch.object(run, "WORKERS", SLOTS), patch.object(routes, "routes", extended)):
        require(run.require_native() == pin, "wrong diagnostic")
        routes.main()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    pins = digest_pins()
    for key in ("carry", "interval"):
        parser.add_argument(key, type=Path)
        parser.add_argument("--" + key + "-sha", default=pins[key])
    args = parser.parse_args()
    payloads()
    payloads(1)
    print("build free collected bytes slots refunded last released")
    check(args.carry, "carry", args.carry_sha)
    check(args.interval, "interval", args.interval_sha)
