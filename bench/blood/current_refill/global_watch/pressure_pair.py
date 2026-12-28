"""Pair watch registration strategies under the existing two reuse checks."""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
import os
from pathlib import Path
from unittest.mock import patch

from . import armed_reuse, pressure_calls, public, vacancy_gate

EXAMPLES = {"armed": armed_reuse.PIN, "registered": vacancy_gate.ARMED_PRESSURE}
STORES = {"armed": "a708e9fe144aad13654dfdef367ca3f6663ec1a6f36bf57a925361cf04e5114b",
          "registered": "2228e1c74d9d64f99c385b5846e10f74948a8f748ede7ec50fea58c4fa653da2"}


def plan(reverse):
    for n, (block, case, _) in armed_reuse.order(reverse):
        for arm in reversed(EXAMPLES) if reverse else EXAMPLES:
            yield n, (block, case, arm)


def capture(path, paths, reverse):
    affinity = os.sched_getaffinity(0)
    binaries = dict(zip(EXAMPLES, paths, strict=True))
    with ExitStack() as stack:
        apps = {name: stack.enter_context(public.hosts(binary.resolve(), EXAMPLES[name]))
                for name, binary in binaries.items()}
        stream = stack.enter_context(path.open("x"))
        try:
            for n, point in plan(reverse):
                arm = point[-1]
                row = armed_reuse.sample(apps[arm][n], binaries[arm], n, point)
                print(json.dumps(row), file=stream, flush=True)
                print(n, point, row.get("failure", row.get("error")), flush=True)
        finally:
            os.sched_setaffinity(0, affinity)


def replay(path, reverse=False):
    failed = False
    with path.open() as stream:
        for line, (n, point) in zip(stream, plan(reverse), strict=True):
            failed |= armed_reuse.audit(json.loads(line), n, point, EXAMPLES.copy())
    return int(failed)


def calls(path, binaries=None):
    order = [(n, arm) for n in (1, 2, 4) for arm in STORES]
    with patch.object(pressure_calls, "PINS", STORES), patch.object(pressure_calls, "PLAN", order):
        if binaries:
            pressure_calls.capture(path, dict(zip(STORES, binaries, strict=True)))
        pressure_calls.replay(path.read_text().splitlines())


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", nargs=2, type=Path, metavar=("ARMED", "REGISTERED"))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reverse", action="store_true")
    mode.add_argument("--calls", action="store_true")
    args = parser.parse_args()
    if args.calls:
        calls(args.path, args.capture)
    else:
        if args.capture:
            capture(args.path, args.capture, args.reverse)
        raise SystemExit(replay(args.path, args.reverse))
