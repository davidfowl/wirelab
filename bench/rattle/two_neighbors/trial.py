"""Keep the original workload and add a second neighboring worker."""
import argparse
from contextlib import contextmanager
from itertools import permutations
import json
from pathlib import Path
from statistics import median
import subprocess
from unittest.mock import patch

from bench.rattle.ready_probe import trial as prior
from bench.rattle.local_probe import trial as local
from bench.scale.rattle_active_skew import load, report, trial
from bench.scale.rattle_claim_expiry import admission, pins
from bench.scale.rattle_ready_helper import active, admission as guarded, terminal
from bench.scale.rattle_watches.trial import require, metrics

RING = "98f2c0908ed817bc3d605bbb78b02820624b775fae3649c8b36b39c642e61d26"
# Preserve #379 order. Replace the two earlier probe positions.
ORDER = ("stock", "localSingle", "reserveSpread", "ringSingle", "Hyper", "localSpread", "reserveSingle", "ringSpread")


def config(arm):
    if arm in ("ringSingle", "ringSpread"):
        return "ring", 4, arm[4:].lower()
    return local.config(arm)


@contextmanager
def plan():
    with local.plan(), patch.dict(pins.PINS, ring=RING), patch.multiple(
            trial, ORDER=ORDER, config=config), patch.object(admission, "ARMS", ("guard", "ring")):
        yield


def capture(path, folder, driver, hyper, reverse):
    prior.setup(driver)
    bins = {arm: folder/arm for arm in ("local", "ring", "reserve", "stock")}
    bins["Hyper"] = hyper
    pins.verify(bins)
    with path.open("x") as stream:
        for n, arm in trial.schedule(reverse):
            name, width, _ = config(arm)
            row = dict(round=n, arm=arm, driver=load.DRIVER, server_sha=pins.PINS[name],
                       workers=[8//width]*width if width else [], slots=[1024//width]*width if width else [])
            try:
                row.update(trial.launch(bins, driver, arm))
            except (AssertionError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
            print(n, arm, row.get("failure", "ok"), flush=True)
    pins.verify(bins)
    prior.setup(driver)


def summarize(groups):
    print("order arm GET/s CPU-us dispatch-ms exchange-ms PSS-KiB")
    for n, block in enumerate(groups):
        for arm in ORDER:
            cols = [median(x) for x in zip(*map(metrics, block[arm]))]
            print(n, arm, *(round(cols[j], 3) for j in (0, 1, 3, 4, 6)))
    print("100ms: arm waves launches-dispatch launches-write launches-exchange max-dispatch-ms max-write-ms max-exchange-ms")
    for arm in ORDER:
        print(arm, *active.tails([row for group in groups for row in group[arm]]))
    print("arm control wins rate CPU dispatch exchange PSS")
    for shape in ("Single", "Spread"):
        arm = "ring"+shape
        for control in ("reserve"+shape, "local"+shape, "stock", "Hyper"):
            print(arm, control, *(round(x, 4) for x in report.paired(groups, arm, control)))


def ring(edges):
    """Room IDs are live epoll FDs, whose numeric order need not match startup."""
    ids = sorted({x for home, target, _ in edges for x in (home, target)})
    require(len(ids) <= 4 and all(i > 0 for i in ids), "room limit")
    require(all(tag in (2, 3) for _, _, tag in edges), "identity")
    for order in permutations(range(4), len(ids)):
        labels = dict(zip(ids, order))
        if all((labels[target]-labels[home]) % 4 == (1 if tag == 2 else 3)
               for home, target, tag in edges):
            return
    raise ValueError("inconsistent ring")


def check_terminal(row):
    require("failure" not in row, row.get("failure", "failed"))
    require(row["sha256"] == RING and row["replies"] == 4*terminal.COUNT, "replies")
    seen, edges = set(), set()
    totals = dict(sit=0, leave=0)
    for line in row["events"]:
        mark, home, target, tag, token, end = line.split()
        home, target, tag, token = map(int, (home, target, tag, token))
        require(mark == "visit" and end in totals, "terminal")
        require((target, token) not in seen, "duplicate token")
        seen.add((target, token))
        edges.add((home, target, tag))
        totals[end] += 1
    ring(edges)
    require(any({tag for _, target, tag in edges if target == owner} == {2, 3}
                for _, owner, _ in edges), "missing second direction")
    require(min(totals.values()) > 0, "missing terminal")
    return totals, sorted(edges)


def run(args):
    path = args.path
    if args.capture:
        prior.clean()
        sources = [p.resolve() for p in args.capture]
        if args.mode == "admission":
            admission.capture(path, *sources)
        elif args.mode == "terminal":
            terminal.capture(path, *sources, "ring")
        else:
            capture(path, *sources, args.reverse)
    if args.mode == "admission":
        with path.open() as stream:
            return guarded.replay(stream)
    if args.mode == "terminal":
        print(check_terminal(json.loads(path.read_text())))
        return 0
    with path.open() as stream:
        groups = [trial.read(stream, args.reverse)]
    if args.with_reverse:
        require(not args.reverse, "forward first")
        with args.with_reverse.open() as stream:
            groups.append(trial.read(stream, True))
    print(sum(row["checked"] for group in groups for arm in group.values() for row in arm), "checked")
    if not args.reverse:
        summarize(groups)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["terminal", "admission", "active"])
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs="+", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--with-reverse", type=Path)
    args = parser.parse_args()
    if args.mode != "active" and (args.reverse or args.with_reverse):
        parser.error("reverse applies to the active trial")
    if args.capture and len(args.capture) != (3 if args.mode == "active" else 1):
        parser.error("supply the binary directory plus driver and Hyper for active")
    with plan():
        raise SystemExit(run(args))
