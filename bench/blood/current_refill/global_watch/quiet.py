"""Run both existing orders, recording CPU contention outside each trial."""
from argparse import ArgumentParser
import json
from pathlib import Path
import resource
from time import monotonic_ns
from unittest.mock import patch

from . import scale

PIN = "8441c0f6749a250b670dde0af957c5645e9aac6c3956f342fa042ba623d38f8c"


def counters():
    cpu = dict(line.split() for line in Path("/sys/fs/cgroup/cpu.stat").read_text().splitlines())
    kids = resource.getrusage(resource.RUSAGE_CHILDREN)
    return dict(wall_us=monotonic_ns() // 1000, group_us=int(cpu["usage_usec"]),
                children_us=round((kids.ru_stime + kids.ru_utime)*1e6),
                periods=int(cpu["nr_periods"]), throttled=int(cpu["nr_throttled"]))


def capture(dest, paths):
    original = scale.queue.trial
    with (dest / "quiet-cpu.jsonl").open("x") as log:
        def measured(arm, size, bins):
            start = counters()
            try:
                return original(arm, size, bins)
            finally:
                delta = {k: v-start[k] for k, v in counters().items()}
                print(json.dumps(dict(arm=arm, clients=size, **delta)), file=log, flush=True)

        with patch.object(scale.queue, "trial", measured):
            for reverse, file in ((False, "quiet.jsonl"), (True, "quiet-reverse.jsonl")):
                scale.capture(dest / file, scale.plan(reverse), PIN, *paths)


def replay(dest):
    plan = scale.plan()
    lines = (dest / "quiet-cpu.jsonl").read_text().splitlines()
    samples = list(map(json.loads, lines))
    for row, (_, _, size, arm) in zip(samples, plan + plan[::-1], strict=True):
        scale.require((row["arm"], row["clients"]) == (arm, size), "different schedule")
        scale.require(row["wall_us"] > 0 and min(row["group_us"], row["children_us"],
                                                row["periods"], row["throttled"]) >= 0, "bad counters")
    for order in (samples[:len(plan)], samples[len(plan):]):
        print({k: sum(r[k] for r in order) for k in
               ("wall_us", "group_us", "children_us", "periods", "throttled")})
    a = scale.replay(dest / "quiet.jsonl", plan, PIN)
    b = scale.replay(dest / "quiet-reverse.jsonl", plan[::-1], PIN)
    return scale.decision(a, scale.NORMAL, b)


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--capture", type=Path, nargs=4, metavar=("OUT", "NGINX", "HYPER", "CANDIDATE"))
    args = p.parse_args()
    if args.capture:
        capture(args.directory, [p.resolve() for p in args.capture])
    raise SystemExit(replay(args.directory))
