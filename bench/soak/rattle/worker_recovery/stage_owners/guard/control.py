"""Check readiness and worker-local releases independently of RSS measurements."""
from argparse import ArgumentParser
from contextlib import redirect_stdout
import json
from pathlib import Path

from ...fixed_stage.controls import previous, verify_waits, control
from ...report import require
from ...shared_idle.replay import records
from .trial import GUARD


def capture(app, folder, digest):
    require(control.pins("Rattle", app) == [digest], "wrong build")
    folder.mkdir()
    with (folder/"guard-credit.jsonl").open("x") as stream, redirect_stdout(stream):
        previous.credit.capture("Rattle", app, False)
    stop = control.quiet_stop(app)
    waits = [control.waits.observe(app, n) for n in (1, 2)]
    with (folder/"waits.jsonl").open("x") as stream:
        print(json.dumps(dict(arm="handoff", sha256=digest, stop_ns=stop, waits=waits)), file=stream)
    require(control.pins("Rattle", app) == [digest], "changed build")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--build", type=Path)
    parser.add_argument("--digest", default=GUARD)
    args = parser.parse_args()
    if args.build:
        capture(args.build.resolve(), args.folder, args.digest)
    previous.grants(args.folder, {"guard": args.digest})
    row, = records(args.folder/"waits.jsonl")
    verify_waits(row, args.digest)
    print("Guarded waits, quiet stop and credit passed")
