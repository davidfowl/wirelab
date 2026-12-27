"""Recheck all four blocks including startup policy, exact read windows and growth misses."""
import argparse
from pathlib import Path
from unittest.mock import patch

from ..active_return import replay as gate
from ..process_pages import replay as pages
from ..report import require
from ..resident_entry import control, replay as entry
from .capture import ARMS
from . import width

HERE = Path(__file__).parent
PINS = dict(
    shipping="91a12aad600313970b9bf8368f3cec9b71ed0aaa3d3bfcaad904c63cbae6964d",
    handoff="acd598b8d6f6b9858cf763b0d465f2e26db806b826bebfd71c0f1b67035f4386",
    hold="2a4bbffa58592f72900ad2c577262ee11faf60ec69b2987eca91f0587ff66e41",
)


def snapshots(cuts):
    groups = [c["groups"] for c in cuts]
    huge, advised, skew = zip(*(pages.pages(c) for c in cuts), strict=True)
    rss = [sum(g["Rss"] for g in cut.values()) for cut in groups]
    return dict(quiet_series=[c["quiet_kib"] for c in cuts],
                anon_huge=list(huge), advised=list(advised), skew=list(skew),
                other_rss=[r - h for r, h in zip(rss, huge, strict=True)],
                virtual_series=[sum(g["Size"] for g in cut.values()) for cut in groups])


def trials(order, flags, mode, reverse, pins, launcher):
    # Preserve every driver, sampler, per-reader and CPU check. The
    # cut follows the corresponding ordinary VmRSS measurement.
    results = entry.trials(order, {k: pins[k] for k in ARMS}, reverse)
    pages.policy(flags, order[1], mode, launcher)
    cuts = iter(order[2])
    for row in results:
        n = len(row["first_reads"])
        row.update(mode=mode, **snapshots([next(cuts) for _ in range(n)]))
        require(row["anon_huge"] == row["huge"], "huge pages")
        if mode == "disable":
            require(max(row["anon_huge"]) == 0, "resident huge pages with disabled policy")
    return results


def controls(folder, pins):
    records = gate.cold.records
    timer, = records(folder / "timers.jsonl")
    gate.timers.check(timer, pins["hold"])
    gate.grants(folder, {k: pins[k] for k in ARMS})
    for arm in ARMS:
        waiter, = records(folder / f"{arm}-waits.jsonl")
        control.check(waiter, arm, pins[arm])
        print(arm, "stop ms", waiter["stop_ns"] / 1e6)
    for row, case in zip(records(folder / "shipping-trace.jsonl"), width.paused.CASES, strict=True):
        width.paused.check(row, "shipping", pins["shipping"], case)
    projections = []
    # The original staged listener should match the projected read
    # widths without mapping at the pause. The first promotion should
    # still lose them. Keep independent mapping and width checks.
    for root, arm, digest in [(entry.HERE, "previous", gate.cold.PINS["both"]),
                              (entry.HERE, "handoff", entry.PINS["handoff"]),
                              (folder, "handoff", pins["handoff"])]:
        runs = records(root / f"{arm}-trace.jsonl")
        for row, case in zip(runs, width.paused.CASES, strict=True):
            point = width.resume(row, digest, case, arm)
            print(digest[:8], *case, "positive reads", len(row["reads"]))
            if point:
                projections.append(point)
    matches = width.check(projections)
    require(matches == [True] * 4 + [False] * 4 + [True] * 4, "crossing widths")
    print("Staged and restored widths match. Initial promotion differs at all four cuts.")


def verify(folder):
    orders, results = [], []
    pins = launcher = None
    for reverse, name in enumerate(("first", "review")):
        series = folder / name
        meta, = gate.cold.records(series / "leaders.jsonl")
        if not reverse:
            pins = meta["hashes"]
            launcher = gate.cold.records(series / "inherit.jsonl")[0]["launcher"]
            require(len(launcher) == 64 and bytes.fromhex(launcher).hex() == launcher, "launcher")
            if folder.resolve() == HERE.resolve():
                require(pins == PINS and launcher == pages.LAUNCHER, "archive digests")
        with patch.object(gate, "ARMS", ARMS):
            gate.barrier(meta, bool(reverse), pins)
        for mode in pages.MODES[::-1] if reverse else pages.MODES:
            flags = gate.cold.records(series / f"{mode}.jsonl")
            order = gate.cold.load(series / mode)
            orders.append(order)
            results.extend(dict(series=name, **row) for row in
                           trials(order, flags, mode, bool(reverse), pins, launcher))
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
