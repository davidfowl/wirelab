"""Measure how long a real second guest waits while held by its helper."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import median
from unittest.mock import patch

from . import pair, visits
from ..switch_build import change
from ..gates import require

PIN = "1cfd0d82492c2cb99e6bed34cd7431c725398b1b96b207eabcb4e7df0e1c4134"


def log(src):
    # Reuse the previous worker and room attribution, with one record
    # after both visits to avoid writing a trace between the two.
    marked = visits_log(src)
    _, suffix = marked.split("priv fn help_here<")
    head = suffix.split("    for _ in 0..8 {")[0]
    paired = pair.workers(src)
    first, body = paired.split("priv fn help_here<")
    body = body.split("priv fn helper<")[0]
    body = body[body.index("    for _ in 0..4 {"):]
    body = change(body, "        if move first is .Some(one)", """        let start = std.sys.Clock.now()
        let key = if first is .Some(guest) { guest.place } else { NEVER }
        if move first is .Some(one)""")
    body = change(body, "        let .Some(two) = move second else { return }", """        let .Some(two) = move second else { return }
        let next = two.place
        let middle = std.sys.Clock.now()""")
    visit = "        visit_guest(listener, options, app, control, budget, move two)"
    body = change(body, visit, visit + r"""
        let finish = std.sys.Clock.now()
        std.sys.Stdio.write_out("$worker $part $key $next $start $middle $finish\n") ?? ()""")
    return first + "priv fn help_here<" + head + body + "priv fn helper<" + suffix.split("priv fn helper<")[1]


visits_log = visits.log


def waits(row, shape):
    from . import demand
    require(row["server"] == PIN and row["driver"] == demand.DRIVER and row["shape"] == shape, "pins")
    demand.validate(row, 1, 4, shape)
    left, right = row["window"]
    require(0 < left < right, "window")
    samples = []
    last = {}
    for line in row["marks"]:
        worker, part, a, b, start, middle, finish = map(int, line.split())
        require(0 <= worker < 4 and 0 <= part < 4 and 0 <= a < 256 and 0 <= b < 256 and a != b, "identity")
        require(0 < start < middle < finish and start >= last.get(worker, 0), "order")
        last[worker] = finish
        if left <= start and finish <= right:
            samples.append((middle - start) / 1000)
    require(samples, "no pairs observed")
    return len(samples), median(samples), max(samples)


if __name__ == "__main__":
    p = ArgumentParser(description=__doc__)
    p.add_argument("path", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--capture", type=Path, nargs=2)
    args = p.parse_args()
    if args.build:
        with patch.object(visits, "log", log):
            visits.marked(args.path)
    else:
        if args.capture:
            with patch.object(visits, "PIN", PIN):
                visits.capture(args.path, *(x.resolve() for x in args.capture))
        for line, shape in zip(args.path.read_text().splitlines(), ("single", "spread"), strict=True):
            print(shape, *waits(json.loads(line), shape))
