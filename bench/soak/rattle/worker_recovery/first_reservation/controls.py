"""Observe held credit and final growth boundaries on the initial-only executable."""
import argparse
from contextlib import redirect_stdout
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ..fixed_stage import controls as prior
from ..report import require
from .capture import pins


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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    capture(args.root.resolve(), args.dest)
