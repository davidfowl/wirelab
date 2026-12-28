"""Apply the existing full listener reuse test to the shared socket."""
from argparse import ArgumentParser
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from unittest.mock import patch

from tests.library.consumers import request, response
from tests.server.admission.handover.window.watch.batch import run as batch
from .gates import sockets
from .queue_trial import hosted, QUEUE, require, run

PINS = {"queue": QUEUE, "bounded": "56dfe12b58f4ee3bb991306f5aa4aefed5ff417480577d07fda3d63511aa6876"}
GET = request(b"GET", b"/stored-body")
BODY = bytes(range(3))


class Client(batch.Client):
    def get(self, data=GET):
        return super().get(data)

    def reply(self):
        return response(self.reader, 200, BODY)


def plan():
    for waiting in (0, 1, 8):
        for count in (1, 2, 4):
            for name in PINS:
                yield waiting, count, name


def trial(binary, count, waiting):
    @contextmanager
    def launch(args, port):
        require(args == [str(binary), str(port)], "unexpected startup")
        with hosted(binary, count, 512, port) as (proc, bound):
            require(bound == port, "wrong listener")
            run.store(port, BODY)
            yield proc

    with patch.multiple(batch, Client=Client, GET=GET, server=launch):
        return batch.trial(binary, 512, waiting)


def capture(path, folder):
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0 and 1")
    with path.open("x") as stream:
        for waiting, count, name in plan():
            binary = folder / name
            digest = sha256(binary.read_bytes()).hexdigest()
            require(digest == PINS[name], "binary")
            row = dict(name=name, sha256=digest, slots=512, waiting=waiting, count=count)
            try:
                row.update(trial(binary, count, waiting))
            except (OSError, AssertionError, ValueError) as error:
                row["failure"] = repr(error)
            print(json.dumps(row), file=stream, flush=True)
            require(sha256(binary.read_bytes()).hexdigest() == digest, "binary changed")


def replay(lines):
    failed = False
    for line, (waiting, count, name) in zip(lines, plan(), strict=True):
        row = json.loads(line)
        require((row["name"], row["count"], row["waiting"], row["slots"], row["sha256"]) ==
                (name, count, waiting, 512, PINS[name]), "case")
        if "failure" in row:
            print(name, count, waiting, row["failure"])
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
        print(name, count, waiting, len(row["closed"]), row["reused"], round(last/1e6, 3), reason)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture.resolve())
    with args.path.open() as stream:
        raise SystemExit(replay(stream))
