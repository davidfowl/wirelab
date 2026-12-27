"""Compare Rattle builds with the unchanged finite overlap workload."""
from bench.soak import run
from .report import require
from .room.eight.refund.interval import listener
from .room.eight.refund.parked import capture as credit
from .room.replay import data


def plan(arms):
    # Each arm runs first twice. Each framing runs first twice per arm.
    # Cross both factors so that process order cannot predict framing order.
    for pair, (swap, chunks_first) in enumerate(
            ((False, False), (True, True), (True, False), (False, True)), 1):
        for arm in arms[::-1] if swap else arms:
            yield pair, arm, chunks_first


def capture(folder, binaries, arms, schedule=plan):
    pins = {k: credit.pins("Rattle", app)[0] for k, app in binaries.items()}
    require(len(set(pins.values())) == len(arms), "same binary")
    require(run.WORKERS == 64 and listener.SLOTS == 8 and listener.WAVES == 3, "workload")
    listener.payloads()
    listener.payloads(1)
    folder.mkdir()
    status = 0
    for pair, arm, reverse in schedule(arms):
        app = binaries[arm]
        path = folder / f"{pair}-{arm}"
        print(path.name, flush=True)
        commands = {"baseline": [str(app.resolve())]}
        result = listener.series(path, commands, listener.ORDER, reverse)
        listener.verify(path, pins[arm], reverse)
        (path / "status").write_text(f"{result}\n")
        status |= result
    return status


def verify(folder, arms, expected=None, schedule=plan):
    pins = dict(expected or {})
    end = 0
    for pair, arm, reverse in schedule(arms):
        path = folder / f"{pair}-{arm}"
        attempts, _, _ = data(path)
        pin = pins.setdefault(arm, attempts[0]["sha256"])
        results = listener.verify(path, pin, reverse)
        require(end < attempts[0]["begin_ns"], "overlapping starts")
        end = attempts[-1]["end_ns"]
        failed = any(a["misses"] or a["quiet_over"] or a["over_peak"] for a in attempts)
        require((path / "status").read_text() == f"{int(failed)}\n", "changed driver status")
        for result in results:
            yield dict(pair=pair, arm=arm, **{k: result[k] for k in (
                "work", "served", "errors", "first_kib", "quiet", "growth", "cold_miss",
                "peak", "ceiling_kib", "over_plan", "over64", "cpu_us", "p99_ms",
                "slowest_ms", "driver_ns", "queued_ns")})
    require(len(set(pins.values())) == len(arms), "same binary")
