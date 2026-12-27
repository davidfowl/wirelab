"""One-worker upload boundaries and guarded-release controls outside the timed runs."""
import argparse
from contextlib import redirect_stdout
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ..guarded_residency import controls as previous
from ..report import require
from ..resident_entry import control, paused
from ..shared_idle.replay import records
from .capture import ARMS, HERE, pins

STAGE = 256 * 1024
CASES = [(kind, n, paused.SMALL if kind == "small" else paused.LARGE)
         for kind, n in paused.CASES] + [
             ("fixed", 16384, size) for size in (STAGE - 1, STAGE, STAGE + 1)
         ]


def fixed(row, total, n):
    """Extract positive TCP reads between each pair of marker boundaries."""
    header, prefix, tail, length = paused.request("fixed", n)
    require(total == length and len(prefix) == n, "fixed length")
    marker = len(paused.credit.FREE)
    phases = [n, len(tail)]
    if n == 16384:
        phases = [n, 16384, len(tail) - 16384]
    reads = iter(row["reads"])
    offset = decoded = 0
    crossing = None
    windows = []

    def take():
        nonlocal offset
        offer, got = next(reads, (0, 0))
        require(type(got) is int and type(offer) is int and 0 < got <= offer, "read")
        offset += got
        return offer, got

    require(take() == (8192, len(header)), "header")
    for size in phases:
        begin = decoded
        offers, counts = [], []
        while size > 0:
            offer, got = take()
            offers.append(offer)
            counts.append(got)
            decoded += got
            size -= got
            if crossing is None and decoded >= 16384:
                crossing = offset
        require(size == 0 and take() == (8192, marker), "pause or successor")
        windows.append((total, begin, counts, offers))
    require(decoded == total and next(reads, None) is None, "trailing reads")
    paused.maps.check(row["maps"], row["reads"])
    if row["arm"] == "stage" and total >= STAGE:
        units = [at for at, op, size, _ in row["maps"] if op == "mmap" and size == paused.UNIT]
        require(units == [crossing], "first shared map")
        require(not any(op == "mremap" for _, op, *_ in row["maps"]), "unexpected remap")
    return windows


def trace(row, arm, digest, case):
    kind, n, total = case
    with patch.object(paused, "LARGE", total):
        require((row["arm"], row["sha256"], row["kind"], row["prefix"], row["length"])
                == (arm, digest, kind, n, total), "upload identity")
        if arm != "stage" or kind != "fixed" or total < STAGE:
            paused.check(row, arm, digest, (kind, n))
        else:
            held = paused.sizes.LIMIT - total
            require((row["held"], row["released"]) == (held, paused.sizes.LIMIT), "paused charge")
            require(row["again"] == (held if n == 16384 else None), "second pause")
            require(row["result"] == f"{total} {paused.sizes.run.checksum(paused.sizes.DATA[:total])}",
                    "body")
        return [] if kind == "chunk" else fixed(row, total, n)


def prove(windows):
    args = [",".join(map(str, (total, used, *counts))) for total, used, counts, _ in windows]
    command = ["lean", "-DwarningAsError=true", "--run", HERE / "Stage.lean"]
    lines = subprocess.check_output([*command, *args], text=True, timeout=90).splitlines()
    require(windows and lines == [",".join(map(str, offers)) for *_, offers in windows],
            "fixed read widths")


def verify_waits(row, digest):
    control.check(row, "handoff", digest)
    spans = [span for log in row["waits"][1] for span in control.waits.releases(log)]
    require([sizes for sizes in spans if sizes] == [[4608 * 1024]], "full staged unmap")


def check(path, hashes):
    # Keep the complete earlier guard controls, including the ordinary 8 MiB unmap.
    previous.check(Path(previous.__file__).parent / "controls", previous.pins())
    expiry, = records(path / "timers.jsonl")
    previous.timers.check(expiry, hashes["hold"])
    previous.grants(path, {arm: hashes[arm] for arm in ARMS})
    windows = []
    for arm in ARMS:
        waiting, = records(path / f"{arm}-waits.jsonl")
        verify = previous.ordinary_waits if arm == "guarded" else verify_waits
        verify(waiting, hashes[arm])
        for row, case in zip(records(path / f"{arm}-trace.jsonl"), CASES, strict=True):
            windows.extend(trace(row, arm, hashes[arm], case))
    prove(windows)


def capture(root, out):
    hashes = pins()
    previous.identify(root, hashes)
    out.mkdir()
    hold = root / "hold"
    with TemporaryDirectory() as tmp, (out / "timers.jsonl").open("x") as stream:
        print(json.dumps(previous.timers.observe(hold, Path(tmp))), file=stream)
    for arm in ARMS:
        app = root / arm
        with (out / f"{arm}-credit.jsonl").open("x") as stream, redirect_stdout(stream):
            previous.credit.capture("Rattle", app, False)
        with (out / f"{arm}-waits.jsonl").open("x") as stream:
            stop = control.quiet_stop(app)
            logs = [control.waits.observe(app, n) for n in (1, 2)]
            print(json.dumps(dict(arm="handoff", sha256=hashes[arm], stop_ns=stop, waits=logs)),
                  file=stream)
        with (out / f"{arm}-trace.jsonl").open("x") as stream:
            for kind, n, total in CASES:
                with TemporaryDirectory() as tmp, patch.object(paused, "LARGE", total):
                    data = paused.observe(root / arm, kind, n, Path(tmp))
                row = dict(arm=arm, sha256=hashes[arm], length=total, **data)
                print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
    previous.identify(root, hashes)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    capture(args.root.resolve(), args.dest)
    check(args.dest, pins())
