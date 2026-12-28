"""Exercise the existing public client gates on the grouped Blood listener."""
from argparse import ArgumentParser
from contextlib import contextmanager
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tests.library import idle_slots
from tests.server.admission.handover import check
from .. import dispatch, split
from ..gates import require

PIN = "00b51ed97f0d5220aa4d037f3a04e3736d818cd647277290abf79951aad9df78"
PARTIAL = "63dc062d2f9a626987ac21f6e8e834dbdb573a07f555aad9c1f7cb129b89f91b"
CALENDAR = "91f6936bc6f1ae0cd82671efead92c4d78ea1b9880a0ac35e56e20de234843f6"
QUIET = "bfb095e74d0ccd91155689032c40f87f7a945086ea288862ea8cccd739ebaf9b"
ALIGNED = "a8862eccfa4191f5d6874ccd92d1a4f7eba517a48ff9856954c7ca21e7b39ea1"
PACED = "a64e22ec91d9228eed3378c59fd204e4dfddf04a39ff3575887f1ff49d12a135"
PRESSURE = "36dbaadb8be86224c3d9db676c2be42f45ced559d87ddf8ee36c08a6041307d6"


def pins(digest):
    return {str(k): digest for k in (1, 2, 4)}


@contextmanager
def hosts(binary, digest=PIN):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "use CPUs 0 and 1")
    require(sha256(binary.read_bytes()).hexdigest() == digest, "example identity")
    with TemporaryDirectory() as tmp:
        apps = {}
        launcher = Path(__file__).with_name("launch.py").resolve()
        for n in pins(digest):
            path = Path(tmp) / ("blood-" + n)
            command = shlex.join([sys.executable, str(launcher), str(binary), n])
            path.write_text(f'#!/bin/sh\nexec {command} "$@"\n')
            path.chmod(0o700)
            apps[n] = path
        yield apps
    require(sha256(binary.read_bytes()).hexdigest() == digest, "changed binary")


def public(app):
    example = ([str(app)], idle_slots.EXAMPLES["blood"][1])
    # Keep the original check and additionally grade the ordinary
    # busy waiter, for which check() prints rounded milliseconds.
    times = []
    original = idle_slots.busy

    def measured(*args, **kwargs):
        elapsed, gap = original(*args, **kwargs)
        times.append(elapsed)
        return elapsed, gap

    with patch.dict(idle_slots.EXAMPLES, blood=example), patch.object(idle_slots, "busy", measured):
        idle_slots.check("blood")
        require(len(times) == 1 and times[0] < idle_slots.LIMIT, f"busy deadline {times}")


def gates(apps):
    failed = False
    for n, app in apps.items():
        for name, test in (("public", public), ("handover", lambda path: check.fault(str(path), 8))):
            print(n, name, flush=True)
            try:
                require(test(app) is None, name)
                print("pass", flush=True)
            except (ValueError, AssertionError, OSError, RuntimeError) as error:
                failed = True
                print("failed", repr(error), flush=True)
    return int(failed)


def capture(apps, file, reverse, digest=PIN):
    failed = False
    with gzip.open(file, "xt") as stream:
        for name, traced in dispatch.order(reverse, pins(digest)):
            try:
                row = split.trial(apps[name], traced, analyze=lambda trace: {"trace": trace})
                failed |= not row["passed"]
                print(name, traced, row["waiter_ms"], row["passed"], flush=True)
            except (ValueError, AssertionError, OSError, RuntimeError) as error:
                row = dict(failure=repr(error), traced=traced)
                failed = True
                print(name, traced, row, flush=True)
            print(json.dumps(dict(name=name, sha256=digest, **row)), file=stream, flush=True)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--split", type=Path)
    parser.add_argument("--reverse", action="store_true")
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--paced", action="store_true")
    variant.add_argument("--aligned", action="store_true")
    variant.add_argument("--pressure", action="store_true")
    variant.add_argument("--partial", action="store_true")
    variant.add_argument("--calendar", action="store_true")
    variant.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    pin = PRESSURE if args.pressure else PACED if args.paced else ALIGNED if args.aligned else PIN
    if args.calendar:
        pin = CALENDAR
    if args.quiet:
        pin = QUIET
    if args.partial:
        pin = PARTIAL
    if args.binary:
        with hosts(args.binary.resolve(), pin) as apps:
            result = capture(apps, args.split, args.reverse, pin) if args.split else gates(apps)
    elif args.split:
        result = dispatch.replay(args.split, args.reverse, pins(pin))
    else:
        parser.error("provide --binary or --split")
    sys.exit(result)
