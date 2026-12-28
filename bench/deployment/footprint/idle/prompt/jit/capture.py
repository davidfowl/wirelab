"""Reapply the three-cohort JIT workload in the original and reverse orders."""
import argparse
from contextlib import nullcontext
from functools import partial
import json
import os
from pathlib import Path
from unittest.mock import patch

from bench.deployment.heap.sustained import run as prior
from . import placement

ORIGINAL = tuple(prior.orders())
ORDERS = ORIGINAL + tuple(order[::-1] for order in ORIGINAL)


def fingerprints(folder):
    return prior.fingerprints(folder, names=("shared",))


def builds(root):
    return {name: fingerprints(root / name) for name in ("direct", "shipping")}


def capture(root, separate=False):
    if not __debug__ or os.sched_getaffinity(0) != set(range(5)):
        raise ValueError("expected assertions and CPUs 0-4")
    if any(k.upper().startswith(("DOTNET_GC", "DOTNET_TIERED", "COMPLUS_", "LD_PRELOAD"))
           or k in ("DOTNET_PROCESSOR_COUNT", "GOMAXPROCS") for k in os.environ):
        raise ValueError("unexpected runtime overrides")
    pins = builds(root)
    for key, digest in pins["shipping"].items():
        if (digest != pins["direct"][key]) != (key == "jit/Http11.dll"):
            raise ValueError(f"unexpected build difference for {key}")
    with (root / "builds.json").open("x") as out:
        print(json.dumps(pins, indent=2, sort_keys=True), file=out)
    options = dict(driver_prefix=placement.prefix(placement.DRIVER), observe=placement.snapshot) if separate else {}
    measure = partial(prior.active.measure, include_driver=True, **options)
    with (placement.separate() if separate else nullcontext(),
          patch.object(prior, "fingerprints", partial(prior.fingerprints, names=("shared",))),
          patch.object(prior.active, "measure", measure),
          patch.object(prior, "orders", lambda: iter(ORDERS))):
        # Historical names stock/repeat refer to the direct reader and lazy to shipping.
        prior.run(root / "direct", root / "shipping", root / "trials.jsonl")
        prior.run(root / "direct", root / "shipping", root / "idle.jsonl", idle=True)
    if builds(root) != pins:
        raise ValueError("build changed during measurements")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--separate", action="store_true", help="pin server, driver and parent to disjoint CPUs")
    args = parser.parse_args()
    capture(args.root.resolve(), args.separate)
