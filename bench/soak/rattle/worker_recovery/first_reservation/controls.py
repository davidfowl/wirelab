"""Observe held credit and final growth boundaries on the initial-only executable."""
import argparse
from contextlib import redirect_stdout
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ..fixed_stage import controls as prior
from ..report import require
from .capture import HERE, pins


def capture(root, out):
    hashes = pins()
    prior.previous.identify(root, hashes)
    out.mkdir()
    app = root / "initial"
    with TemporaryDirectory() as tmp, (out / "timers.jsonl").open("x") as stream:
        print(json.dumps(prior.previous.timers.observe(root / "initial_hold", Path(tmp))), file=stream)
    with (out / "initial-credit.jsonl").open("x") as stream, redirect_stdout(stream):
        prior.previous.credit.capture("Rattle", app, False)
    with (out / "initial-waits.jsonl").open("x") as stream:
        stop = prior.control.quiet_stop(app)
        logs = [prior.control.waits.observe(app, n) for n in (1, 2)]
        print(json.dumps(dict(arm="handoff", sha256=hashes["initial"], stop_ns=stop, waits=logs)),
              file=stream)
    with (out / "initial-trace.jsonl").open("x") as stream:
        for kind, n, total in prior.CASES:
            with TemporaryDirectory() as tmp, patch.object(prior.paused, "LARGE", total):
                data = prior.paused.observe(app, kind, n, Path(tmp))
            row = dict(arm="initial", sha256=hashes["initial"], length=total, **data)
            print(json.dumps(row, separators=(",", ":")), file=stream, flush=True)
    prior.previous.identify(root, hashes)


def trace(row, digest, case):
    kind, n, total = case
    if kind != "fixed" or total < prior.STAGE:
        return prior.trace(row, "initial", digest, case), None
    require((row["arm"], row["sha256"], row["kind"], row["prefix"], row["length"]) ==
            ("initial", digest, kind, n, total), "upload identity")
    data = prior.paused.sizes
    held = data.LIMIT - total
    require((row["held"], row["released"]) == (held, data.LIMIT), "paused charge")
    require(row["again"] == (held if n == 16384 else None), "second pause")
    require(row["result"] == f"{total} {data.run.checksum(data.DATA[:total])}", "body")
    with patch.object(prior.paused, "LARGE", total):
        windows = prior.fixed(row, total, n)
    # For 16,383 the first marker comes before crossing, otherwise
    # the very first run of payload reads contains the crossing.
    offset = row["reads"][0][1]
    for _, begin, counts, _ in windows:
        used = begin
        for size in counts:
            offset += size
            used += size
            if used >= 16384:
                break
        if used >= 16384:
            break
        offset += len(prior.paused.credit.FREE)
    unit = prior.paused.UNIT
    require([at for at, op, size, _ in row["maps"] if op == "mmap" and size == unit]
            == [offset], "first shared map")
    remaps = [(at, size, new) for at, op, size, new in row["maps"] if op == "mremap"]
    if total == prior.STAGE:
        require(not remaps, "unexpected boundary growth")
    else:
        require(len(remaps) == 1 and remaps[0][1:] == (unit, unit * 2), "expected final doubling")
        # A direct resize precedes the read of up to 64 KiB. A final
        # buffered append can happen after the last payload read.
        markers = (2 if n == 16384 else 1) * len(prior.paused.credit.FREE)
        decoded = remaps[0][0] - row["reads"][0][1] - markers
        require(prior.STAGE - 65536 < decoded <= total, "remap position")
    return windows, (total, unit if remaps else prior.STAGE)


def rejected(row, digest, case):
    # Apply the old final-growth check to this same trace. The label
    # selects the rule. The digest stays that of the measured binary.
    try:
        prior.trace(dict(row, arm="stage"), "stage", digest, case)
    except ValueError as exc:
        if str(exc) != "unexpected remap":
            raise
        return True
    return False


def check(path, hashes):
    digest = hashes["initial"]
    expiry, = prior.records(path / "timers.jsonl")
    prior.previous.timers.check(expiry, hashes["initial_hold"])
    prior.previous.grants(path, {"initial": digest})
    waiting, = prior.records(path / "initial-waits.jsonl")
    prior.verify_waits(waiting, digest)
    windows, points, losses = [], [], []
    for row, case in zip(prior.records(path / "initial-trace.jsonl"), prior.CASES, strict=True):
        reads, point = trace(row, digest, case)
        windows.extend(reads)
        if point:
            points.append(point)
            fail = rejected(row, digest, case)
            require(fail == (case[2] > prior.STAGE), "staged control sensitivity")
            if fail:
                losses.append(case)
    prior.prove(windows)
    cmd = ["lean", "-DwarningAsError=true", "--run", HERE / "Initial.lean"]
    out = subprocess.check_output([*cmd, *(str(n) for n, _ in points)], text=True, timeout=90)
    require(points and list(map(int, out.splitlines())) == [c for _, c in points], "boundary model")
    print("Initial-only traces rejected by staged final-growth check", losses)
    return losses


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    capture(args.root.resolve(), args.dest)
    check(args.dest, pins())
