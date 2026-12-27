"""Observe worker read offers and mappings around both capacity transitions."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..last_growth import sizes
from ..parked_collect import maps
from ..report import require
from ..visit import probe, replay

HERE = Path(__file__).parent
ARMS = ("ordinary", "charged", "shared")
LOCAL, SMALL, STAGE, UNIT = 32768, 258048, 524192, 524288
STEPS = (1, 8193, LOCAL, LOCAL + 1, 65536, SMALL, SMALL + 1, 300000,
         STAGE, STAGE + 1, sizes.LIMIT)


def plans():
    sums = {n: sizes.run.checksum(sizes.DATA[:n]) for n in STEPS}
    for kind in maps.KINDS:
        yield [(kind, n, *probe.pair(kind, n, sums)) for n in STEPS]


def capture(app):
    digest, = probe.credit.pins("Rattle", app)
    for plan in plans():
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            maps.observe(app, plan, folder)
            rows = list(probe.assign(probe.spans(folder), plan))
            events = list(maps.mappings(folder))
        require(probe.credit.pins("Rattle", app) == [digest], "changed executable")
        print(json.dumps(dict(sha256=digest, reads=rows, maps=events), separators=(",", ":")), flush=True)


def interval(plan):
    # First eligible mapping. A fixed length up to SMALL stays local.
    # With chunked framing the charged limit is 4 MiB for every pair.
    start = 0
    for kind, n, wire, _, head in plan:
        if kind == "fixed" and n > SMALL:
            low = start + head + LOCAL + 1
            return low, min(start + len(wire), low + 8191)
        if kind != "fixed" and n == LOCAL + 1:
            suffix = b"\r\n0\r\n\r\n" + probe.credit.FREE
            require(wire.endswith(suffix), "payload ending")
            return start + len(wire) - len(suffix), start + len(wire)
        start += len(wire)
    raise ValueError("no first crossing")


def offers(spans):
    # Non-width offers have already passed Visit's payload checks.
    # In particular "many" cannot reach this path.
    for width, head, size, cursor, offer, _ in spans:
        if offer != width and size > SMALL:
            for cap in (LOCAL, STAGE):
                if cursor <= head + cap:
                    require(cursor + offer <= head + cap, "direct crossing")


def shared(events, bounds):
    low, high = bounds
    at, op, size, _ = events[0]
    require(low <= at <= high and op == "mmap" and size == UNIT, "first stage")
    require(max(max(size, new) for _, _, size, new in events) == sizes.LIMIT + UNIT,
            "full mapping")


def verify(path, arm):
    digest = None
    all_spans = []
    with path.open() as stream:
        for plan, row in zip(plans(), map(json.loads, stream), strict=True):
            digest = digest or row["sha256"]
            require(digest == row["sha256"] and len(digest) == 64 and
                    bytes.fromhex(digest).hex() == digest, "binary digest")
            kind = plan[0][0]
            spans = list(replay.projection(8192, row["reads"], plan))
            maps.check(row["maps"], spans)
            events = maps.summary(row["maps"], maps.first_crossing(plan), charged=(arm == "charged"))
            if arm == "charged":
                maps.direct(spans)
            if arm == "shared":
                offers(spans)
                shared(events, interval(plan))
            print(arm, kind, len(spans), events)
            all_spans.extend(spans)
    print(digest, replay.lean(all_spans))
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--capture", type=Path)
    mode.add_argument("--verify", type=Path)
    parser.add_argument("--arm", choices=ARMS)
    args = parser.parse_args()
    if args.capture:
        capture(args.capture)
    elif not args.arm:
        parser.error("pass --arm to verify a single capture")
    else:
        verify(args.verify, args.arm)
