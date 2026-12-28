"""Keep the 512-slot handover trial and check replies from the store."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
from unittest.mock import patch

from tests.library.consumers import request, response
from tests.server.admission.handover.window.watch.batch import run as burst
from tests.server.admission.handover.window.watch.batch.replay import sockets
from .trial import PINS, WATCHES, program, require, run, verify

GET = request(b"GET", b"/stored-body")
BODY = bytes(range(3))


class Client(burst.Client):
    def get(self, data=GET):
        return super().get(data)

    def reply(self):
        return response(self.reader, 200, BODY)


def trial(binary, arm, waiting):
    @contextmanager
    def launch(args, port):
        require(args == [str(binary), str(port)], "unexpected startup")
        cmd = [*args, "8", "512"]
        if arm != "stock":
            cmd.append(str(WATCHES[arm]))
        with run.server(cmd, port) as proc:
            run.store(port, BODY)
            yield proc

    with patch.multiple(burst, Client=Client, GET=GET, server=launch):
        return burst.trial(binary, 512, waiting)


def plan(large=False):
    if large:
        yield "four", 65
        return
    for waiting in (0, 1, 8):
        for arm in WATCHES:
            yield arm, waiting


def capture(path, folder, variant="sibling", large=False):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0 and 1")
    bins = {k: folder/k for k in ("stock", program("one", variant=variant))}
    verify(bins)
    with path.open("x") as stream:
        for arm, waiting in plan(large):
            name = program(arm, variant=variant)
            row = dict(arm=arm, sha256=PINS[name], slots=512, waiting=waiting)
            try:
                row.update(trial(bins[name], arm, waiting))
            except (OSError, AssertionError, ValueError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
    verify(bins)


def replay(lines, variant="sibling", large=False):
    failed = False
    for line, (arm, waiting) in zip(lines, plan(large), strict=True):
        row = json.loads(line)
        require((row["arm"], row["slots"], row["waiting"], row["sha256"]) ==
                (arm, 512, waiting, PINS[program(arm, variant=variant)]), "case")
        if "failure" in row:
            print(arm, waiting, row["failure"])
            failed = True
            continue
        try:
            sockets(row, 512, waiting)
            require(row["closed"] == list(range(waiting)) and row["reused"] == 512, "extra closures")
            reason = "pass"
        except ValueError as error:
            reason = str(error)
            failed = True
        last = max((end-begin for begin, _, end in row["stamps"]), default=0)
        print(arm, waiting, row["closed"], row["reused"], round(last/1e6, 3), reason)
        if large:
            exact = row["closed"] == list(range(waiting)) and row["reused"] == 512
            late = sum(end - begin >= burst.WINDOW for begin, _, end in row["stamps"])
            print("exact", exact, "late", late, "of", len(row["stamps"]))
    return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    modes = parser.add_mutually_exclusive_group()
    for name in ("oldest", "commit", "balance", "retain", "refill", "serial", "release"):
        modes.add_argument("--" + name, dest="variant", action="store_const", const=name)
    parser.set_defaults(variant="sibling")
    parser.add_argument("--burst", action="store_true")
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture.resolve(), args.variant, args.burst)
    with args.path.open() as stream:
        raise SystemExit(replay(stream, args.variant, args.burst))
