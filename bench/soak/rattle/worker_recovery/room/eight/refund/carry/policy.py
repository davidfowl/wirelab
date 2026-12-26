"""Extra route controls and projected atomic updates for the carry diagnostic."""
from pathlib import Path
import subprocess
from unittest.mock import patch

from bench.soak import run
from bench.soak.rattle import routes
from .....burst.measure import Chunks
from .....report import require
from .....turnover.measure import payloads
from .. import counts

HERE = Path(__file__).parent


async def controls(port):
    """Hold a tiny chunked grant across two full refunds and check both edges."""
    tiny, other = run.Peer(port), run.Peer(port)
    observations = []

    async def check(full, small, held, calls):
        free = run.BUDGET - held * run.LARGEST
        await other.get(b"/free", str(free).encode())
        totals = await counts.totals(port)
        require(totals["trim"] == 1, "carry controls need trim")
        expected = (full + small, full * run.LARGEST + small, full * run.LARGEST + 8 * small,
                    full + small, small, calls)
        actual = tuple(sum(totals[k] - initial[k] for k in totals if k.startswith(field + "_"))
                       for field in counts.FIELDS)
        require(actual == expected, f"carry controls expected {expected}, got {actual}")
        observations.append((free, *actual))

    try:
        initial = await counts.totals(port)
        require(not any(v for k, v in initial.items() if k.startswith("released_")), "small route cleanup")
        await other.upload(*payloads(1)[0], True)
        await check(0, 1, 0, 0)

        driver = Chunks(port, 0)
        await driver.reserve(tiny)
        await check(0, 1, 1, 0)
        for i in range(2):
            await other.upload(*payloads()[i], False)
            await check(i + 1, 1, 1, 0)
        driver.payload, driver.total = payloads(1)[1]
        await driver.finish(tiny)
        await tiny.get(b"/echo?held", b"?held")
        await check(2, 2, 0, 1)
        await other.upload(*payloads(1)[2], True)
        await check(2, 3, 0, 1)
        print("carry controls (free, collected, bytes, slots, refunded, last, released)", observations)
    finally:
        tiny.close()
        other.close()


def preflight():
    original = routes.routes

    async def extended(port, child):
        await original(port, child)
        await controls(port)

    with patch.object(routes, "routes", extended):
        routes.main()


def steps(wave):
    """Reconstruct the schedule between the five checked credit reads.

    The six concurrent full refunds are interchangeable here. The CSV does
    not expose the bit, intermediate atomic values or failed retries.
    """
    limit, capacity = run.LARGEST, run.BUDGET
    enabled = wave["build"] == "trim"
    tiny_last = wave["final_size"] == 1
    # 0 takes one grant, 1 returns it, 2 returns with a full collection.
    full = 2 if enabled else 1
    phases = ([0] * 7, [full] * 6, [0], [full if tiny_last else 1], [1 if tiny_last else full])
    free, pending = capacity, False
    for i, actions in enumerate(phases):
        for op in actions:
            raw = 2 * free + int(pending)
            free += limit if op else -limit
            pending |= op == 2
            if free == capacity:
                pending = False
            # Expect the enabled diagnostic to call only on the last
            # return, independently of the size of that last collection.
            call = enabled and i == 4
            yield f"{capacity},{raw},{limit},{op}", f"{2 * free + int(pending)} {int(call)}"
        require(free == wave[f"free_{i}"], "unmatched projected credit")


def check_lean(events):
    cases = [case for wave in events if wave["build"] != "last" for case in steps(wave)]
    output = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Carry.lean",
                                      *(arg for arg, _ in cases)], text=True)
    require(output.splitlines() == [expected for _, expected in cases], "Lean carry updates")
