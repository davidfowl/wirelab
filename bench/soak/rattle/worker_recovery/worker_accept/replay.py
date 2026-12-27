"""Tie worker eligibility, publication and cold miss counts to the native adapters."""
import argparse
from os import environ
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.server.shutdown.handover.rattle import replay as handover
from ..active_return import replay as gate
from ..report import require
from ..resident_entry import control, replay as entry
from ..worker_pages import replay as previous, width
from . import wake
from .capture import APPS, ARMS, GATES

HERE = Path(__file__).parent
records = gate.cold.records


def prefix():
    with TemporaryDirectory() as root:
        src = HERE.parent / "activation" / "Eligible.lean"
        cmd = ["lean", "-DwarningAsError=true"]
        subprocess.run([*cmd, f"--root={src.parent}", "-o", Path(root, "Eligible.olean"), src],
                       check=True, timeout=180)
        output = subprocess.check_output([*cmd, "--run", HERE / "Prefix.lean"],
                                         env=dict(environ, LEAN_PATH=root), text=True, timeout=180)
    return [int(s) for s in output.splitlines() if s.isdecimal()]


def controls(folder, pins):
    forecasts = prefix()
    for arm, row in zip(GATES, records(folder / "wake.jsonl"), strict=True):
        digest = pins[arm + "_hold"]
        counts = wake.check(row, arm, digest)
        if arm == "narrow":
            require(counts == forecasts, "Lean prefix")
        print(arm, "distinct pollers before each connection", counts)
        timer, = records(folder / f"{arm}-timers.jsonl")
        gate.timers.check(timer, digest)

    handover.replay(records(folder / "transfer.jsonl"), 1)
    gate.grants(folder, {k: pins[k] for k in ARMS})
    projections = []
    for arm in ARMS:
        waiter, = records(folder / f"{arm}-waits.jsonl")
        # The resident-entry probe uses 'handoff' for the promoted,
        # guarded variant. The digest distinguishes the two adapters.
        label = "shipping" if arm == "shipping" else "handoff"
        control.check(waiter, label, pins[arm])
        print(arm, "stop ms", waiter["stop_ns"] / 1e6)
        for row, case in zip(records(folder / f"{arm}-trace.jsonl"), width.paused.CASES, strict=True):
            if arm == "shipping":
                width.paused.check(row, label, pins[arm], case)
            else:
                offer = width.resume(row, pins[arm], case)
                if offer:
                    projections.append(offer)
            print(arm, *case, "positive reads", len(row["reads"]))
    require(width.check(projections) == [True] * 8, "resumed widths")


def barriers(rows, pins, reverse):
    require(set(pins) == set(APPS) and len(set(pins.values())) == len(APPS)
            and all(len(v) == 64 and bytes.fromhex(v).hex() == v for v in pins.values()), "digest set")
    for arm, row in zip(GATES[::-1] if reverse else GATES, rows, strict=True):
        require(row["hashes"] == pins and row["arm"] == arm, "barrier identity")
        cohort = {"shipping": pins["shipping"], arm: pins[arm], "hold": pins[f"{arm}_hold"]}
        with patch.object(gate, "ARMS", ("shipping", arm)):
            gate.barrier(dict(row, hashes=cohort), reverse, cohort)


def trials(order, flags, reverse, pins, launcher):
    with patch.object(entry, "ARMS", ARMS), patch.object(previous, "ARMS", ARMS):
        return previous.trials(order, flags, "inherit", reverse, pins, launcher)


def verify(folder):
    pins = launcher = None
    orders, results = [], []
    for reverse, name in ((False, "first"), (True, "review")):
        series = folder / name
        meta = records(series / "leaders.jsonl")
        flags = records(series / "inherit.jsonl")
        if not reverse:
            pins, launcher = meta[0]["hashes"], flags[0]["launcher"]
            require(len(launcher) == 64 and bytes.fromhex(launcher).hex() == launcher, "launcher")
            if folder.resolve() == HERE.resolve():
                fields = [line.split() for line in (HERE / "hashes").read_text().splitlines()]
                expected = {key: value for value, key in fields}
                require(len(fields) == len(expected) and {**pins, "launch": launcher} == expected,
                        "archive digests")
        barriers(meta, pins, reverse)
        order = gate.cold.load(series / "inherit")
        orders.append(order)
        results.extend(dict(series=name, **row) for row in trials(order, flags, reverse, pins, launcher))
    gate.cold.prove(orders)
    gate.quiet.prove(orders)
    controls(folder, pins)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, nargs="?", default=HERE)
    rows = verify(parser.parse_args().folder)
    print(*rows[0])
    for row in rows:
        print(*row.values())
    failures = sum(bool(row["misses"] or row["over"]) for row in rows)
    print("Replay complete.", failures, "of", len(rows), "starts missed")
    raise SystemExit(int(failures > 0))
