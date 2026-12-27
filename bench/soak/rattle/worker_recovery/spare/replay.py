"""Replay the original finite limits and account for the direct read offers."""
import argparse
from pathlib import Path

from bench.soak import run
from ..report import require
from ..room.eight.refund.interval import listener
from ..room.replay import data
from .capture import PLAN

HERE = Path(__file__).parent
PER_PERIOD = 3 * 7  # three waves of six concurrent large uploads plus one extra


PINS = {
    ("plain", "ordinary"): "b060e33415ee313d0180aa8ce8c884b88f60be50e14522beaa20e53d2c144a8d",
    ("plain", "spare"): "bb2e3fa666408b98752cc371cb9179c1d9a954a747d426cab25069e4f90ce32c",
    ("trace", "ordinary"): "e8ec19dc4a763a9dd3a6e0a11eb1910a4608a5c17ab634599034eaa353d38565",
    ("trace", "spare"): "0f0f4ef3547d2c722a674cfbef48d527cecffffe5a3a3f9fb0928db4eeadd835",
}


def account(lines, work):
    """One complete period. An attempted read can return no bytes before a park."""
    require(len(lines) == PER_PERIOD, "incomplete counter period")
    totals = dict(attempts=0, offered=0, used=0, short=0, empty=0, grows=0, unused=0)
    # The first buffered region can cross 8192 by up to 8191 bytes.
    # Add the tail below 8192. Every subsequent 40,000-byte chunk
    # can start with another buffered step and end with a short tail.
    limit = 65536 if work == "fixed" else 40000
    extra_chunks = 0 if work == "fixed" else (run.LARGEST - 1) // limit
    buffered_limit = 16383 + 8191 + extra_chunks * (8192 + 8191)
    capacities = []
    for line in lines:
        tag, *values = line.split()
        require(tag == "slots" and len(values) == 10, "counter schema")
        fixed, capacity, tries, offered, used, short, empty, grows, unused, buffered = map(int, values)
        require(fixed == int(work == "fixed"), "framing order")
        # Direct growth starts at capacity >= 8192 and at least doubles.
        require(run.LARGEST <= capacity < 2 * run.LARGEST, "capacity range")
        require(0 <= empty <= short <= tries and 0 <= unused <= min(short, grows)
                and grows <= min(tries, 9) and grows - unused <= tries - empty, "attempt counts")
        require(8192 * tries <= offered <= limit * tries, "direct offer bounds")
        require(8192 <= buffered <= buffered_limit and used >= 0 and used + buffered == run.LARGEST,
                "decoded byte accounting")
        full = tries - short
        partial = short - empty
        require(full * 8192 + partial <= used <= full * limit + partial * (limit - 1),
                "read sizes")
        require(empty * 8192 + partial <= offered - used <= empty * limit + partial * (limit - 1),
                "unused bytes")
        capacities.append(capacity)
        for k, n in zip(totals, (tries, offered, used, short, empty, grows, unused), strict=True):
            totals[k] += n
    return dict(**totals, low=min(capacities), high=max(capacities))


def verify(folder):
    end = 0
    pins = PINS.copy() if folder.resolve() == (HERE / "runs").resolve() else {}
    rows = []
    for phase, arm, reverse in PLAN:
        path = folder / f"{phase}-{arm}"
        attempts, samples, _ = data(path)
        key = ("trace" if phase == "trace" else "plain", arm)
        pin = pins.setdefault(key, attempts[0]["sha256"])
        results = listener.verify(path, pin, reverse)
        require(end < attempts[0]["begin_ns"], "overlapping captures")
        end = attempts[-1]["end_ns"]
        failed = any(a["misses"] or a["over_peak"] or a["quiet_over"] for a in attempts)
        require((path / "status").read_text() == f"{int(failed)}\n", "driver exit")
        trace = path / "slots.txt"
        require(trace.exists() == (phase == "trace"), "trace mode")
        if trace.exists():
            lines = trace.read_text().splitlines()
            require(len(lines) == len(samples) * PER_PERIOD, "trace length")
            for i, sample in enumerate(samples):
                offset = i * PER_PERIOD
                info = account(lines[offset:offset + PER_PERIOD], sample["work"])
                rows.append(dict(arm=arm, work=sample["work"], period=sample["period"],
                                 quiet_kib=sample["quiet_kib"], **info))
        for result in results:
            rows.append(dict(phase=phase, arm=arm, **{k: result[k] for k in (
                "work", "served", "errors", "first_kib", "quiet", "growth", "peak",
                "ceiling_kib", "over_plan", "over64", "cpu_us", "p99_ms", "slowest_ms",
                "driver_ns", "queued_ns")}))
    require(len(set(pins.values())) == 4, "reused executable")
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE / "runs")
    for row in verify(parser.parse_args().folder):
        print(*(f"{k}={v}" for k, v in row.items()))
