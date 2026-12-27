"""Run the unchanged finite overlap workload with balanced order."""
import argparse
from pathlib import Path

from bench.soak import run
from ..report import require
from ..room.eight.refund.interval import listener
from ..room.eight.refund.parked import capture as credit
from ..room.replay import data

HERE = Path(__file__).parent
ARMS = ("ordinary", "capped")
PINS = {
    "ordinary": "b060e33415ee313d0180aa8ce8c884b88f60be50e14522beaa20e53d2c144a8d",
    "capped": "e76bc33bf419e0ca95070b7983a2dcb19a8490d15c95f1a973a7a5ce88448bd2",
}


def plan():
    # Each arm runs first twice. Each framing runs first twice per arm.
    # Cross both factors so that process order cannot predict framing order.
    for pair, (swap, chunks_first) in enumerate(
            ((False, False), (True, True), (True, False), (False, True)), 1):
        for arm in ARMS[::-1] if swap else ARMS:
            yield pair, arm, chunks_first


def capture(folder, binaries):
    pins = {k: credit.pins("Rattle", app)[0] for k, app in binaries.items()}
    require(len(set(pins.values())) == 2, "same binary")
    require(run.WORKERS == 64 and listener.SLOTS == 8 and listener.WAVES == 3, "workload")
    listener.payloads()
    listener.payloads(1)
    folder.mkdir()
    status = 0
    for pair, arm, reverse in plan():
        app = binaries[arm]
        path = folder / f"{pair}-{arm}"
        print(path.name, flush=True)
        commands = {"baseline": [str(app.resolve())]}
        result = listener.series(path, commands, listener.ORDER, reverse)
        listener.verify(path, pins[arm], reverse)
        (path / "status").write_text(f"{result}\n")
        status |= result
    return status


def verify(folder):
    pins = PINS.copy() if folder.resolve() == (HERE / "runs").resolve() else {}
    end = 0
    for pair, arm, reverse in plan():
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
    require(len(set(pins.values())) == 2, "same binary")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE / "runs")
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("ORDINARY", "CAPPED"))
    args = parser.parse_args()
    status = 0
    if args.capture:
        status = capture(args.folder, dict(zip(ARMS, args.capture, strict=True)))
    for row in verify(args.folder):
        print(*(f"{k}={v}" for k, v in row.items()))
    raise SystemExit(status)
