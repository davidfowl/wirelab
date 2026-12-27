"""Retain all cold driver verdicts, including the sampled peak and middle period."""
import argparse
from pathlib import Path
import subprocess
from unittest.mock import patch

from ..active_return import replay as gate
from ..report import require
from . import control, paused
from .capture import ARMS

HERE = Path(__file__).parent
PINS = dict(
    shipping="3a85327232bafb8b41541a4429f4fc5683286eb7c01d22f9f394ce56274a91a4",
    handoff="bf0b49d4b7807f0bbf65b3f277a3cf7ffe82e0b3c403c47891b3cffcd83af4c4",
)


def trials(order, pins, reverse):
    with patch.object(gate, "ARMS", ARMS):
        results = gate.trials(order, pins, reverse)
    samples = iter(order[1])
    cuts = iter(order[2])
    for result in results:
        rows = [next(samples) for _ in result["first_reads"]]
        # The driver's resource clock stops before quiet() and /settle.
        # VmHWM is cumulative even when read during active work.
        duration = sum(row["active_ns"] for row in rows)
        result.update(
            active_ns=duration,
            active_rate=round(result["served"] * 1e9 / duration, 1),
            active_us=round(sum(row["server_cpu_ns"] for row in rows) / (1000 * result["served"]), 1),
            driver_peak=max(row[k] for row in rows for k in ("peak_kib", "quiet_kib", "before_settle_kib")),
            sampler_peak=max(row[k] for row in rows for k in ("rss_kib", "hwm_kib", "rollup_kib", "wave_peak_kib")),
        )
        require(max(result["driver_peak"], result["sampler_peak"]) == result["high"], "peak sources")
        groups = [next(cuts)["groups"] for _ in rows]
        result["huge"] = [sum(g["AnonHugePages"] for g in cut.values()) for cut in groups]
        result["plain"] = [cut["nh"]["Rss"] for cut in groups]
    return results


def rejected(row, digest):
    # Retain the complete failed trace. A late memory event is not an
    # excuse to turn a rejection by the old checker into a passing run.
    try:
        control.check(row, "handoff", digest)
    except ValueError as exc:
        if str(exc) != "missing final wake":
            raise
    else:
        raise ValueError("lost timer rejection")
    require(row["waits"][1][1][-3:] == [
        ["munmap", 4718592], ["wait", -1, 1], ["munmap", 2104]], "changed exit trace")


def probes(folder, pins):
    previous = gate.cold.records(folder / "previous-trace.jsonl")
    prior_hash = previous[0]["sha256"]
    if folder.resolve() == HERE.resolve():
        require(prior_hash == gate.cold.PINS["both"], "prior digest")
        failure, = gate.cold.records(folder / "handoff-exit.jsonl")
        rejected(failure, pins["handoff"])
        print("Archived timer control still fails: missing final wake")
    require(prior_hash not in pins.values() and len(prior_hash) == 64 and
            bytes.fromhex(prior_hash).hex() == prior_hash, "prior control")
    for row, case in zip(previous, paused.CASES, strict=True):
        paused.check(row, "previous", prior_hash, case)
    tests = []
    expected = []
    for arm in ARMS:
        digest = pins[arm]
        waiter, = gate.cold.records(folder / f"{arm}-waits.jsonl")
        control.check(waiter, arm, digest)
        print(arm, "stop ms", waiter["stop_ns"] / 1e6)
        rows = gate.cold.records(folder / f"{arm}-trace.jsonl")
        for row, case in zip(rows, paused.CASES, strict=True):
            at = paused.check(row, arm, digest, case)
            print(arm, *case, "early maps at", at, "positive reads", len(row["reads"]))
            if arm == "handoff":
                kind, n = case
                q = paused.sizes.LIMIT if kind == "chunk" else paused.request(kind, n)[-1]
                tests.append(f"{q},{n}")
                target = min(q, 262144) if at else n
                expected.append(f"{target} {target}")
    # Additional unmeasured edges. Exercise the partial grant cap.
    output = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "Park.lean",
         *tests, "258049,16384", "258048,16384", "258049,16383"], text=True, timeout=180)
    require(output.splitlines() == expected + ["258049 258049", "16384 16384", "16383 16383"],
            "Lean promotion")
    gate.grants(folder, pins)


def verify(folder):
    orders = [gate.cold.load(folder / name) for name in ("first", "review")]
    pins = {r["build"]: r["sha256"] for r in orders[0][0]}
    if folder.resolve() == HERE.resolve():
        require(pins == PINS, "archive digests")
    results = [trials(order, pins, reverse) for reverse, order in enumerate(orders)]
    gate.cold.prove(orders)
    gate.quiet.prove(orders)
    probes(folder, pins)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    series = verify(parser.parse_args().folder)
    failures = 0
    for rows in series:
        print(*rows[0])
        for result in rows:
            print(*result.values())
            failures += bool(result["misses"] or result["over"])
    print("Replay complete.", failures, "of", sum(map(len, series)), "starts missed")
    raise SystemExit(int(failures > 0))
