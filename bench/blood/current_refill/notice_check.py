"""Match a queued half-head and two returning owners to a native watch turn."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic_ns, sleep
from unittest.mock import patch

from tests.server.admission.handover.window.gap.identity import capture, replay
from tests.server.admission.handover.clock.replay import ordered
from .gates import listener, require
from .notice import PINS


def marks(stream):
    raw = os.pread(stream.fileno(), 65536, 0)
    require(len(raw) < 65536, "trace overflow")
    result = []
    for line in raw.splitlines(keepends=True):
        if not line.endswith(b"\n"):
            break
        tag, *data = line.split()
        require(tag in (b"N", b"R", b"C") and len(data) == 4, "unexpected trace")
        result.append([tag.decode(), *map(int, data)])
    return result


def run(app, name):
    digest = sha256(app.read_bytes()).hexdigest()
    require(digest == PINS[name], "wrong native diagnostic")
    row = dict(name=name, sha256=digest, delay_ms=950, starts=[], initial=[])
    get = capture.Client.get
    with TemporaryFile() as stream:
        def on_notice(client, *args, **kwargs):
            if "partial_ns" in row and "noticed_ns" not in row:
                until = monotonic_ns() + 1_000_000_000
                while not marks(stream):
                    require(monotonic_ns() < until, "no notice")
                    sleep(0.0005)
                row["noticed_ns"] = monotonic_ns()
            return get(client, *args, **kwargs)

        with listener(str(app), output=stream) as (proc, port):
            require(proc.args[2:] == ["0", "8"], "capacity")
            with patch.object(capture.Client, "get", on_notice):
                capture.wave(port, row)
        row["marks"] = marks(stream)
    require(sha256(app.read_bytes()).hexdigest() == digest, "changed native diagnostic")
    row["passed"] = row["waiter_ok"] and "reuse_error" not in row
    return row


def verify(row, name):
    require((row["name"], row["sha256"], row["delay_ms"]) == (name, PINS[name], 950),
            "wrong notice control")
    replay.clients(row)
    first, resume, final = row["marks"]
    require(first[0] == "N" and first[2] == 0 and resume[0] == "R", "notice or resume")
    ordered([row["partial_ns"], first[1], row["noticed_ns"], row["first_ns"], resume[1]])
    # The departure can be recorded after the client received the reply.
    ordered([row["noticed_ns"], resume[2], resume[1]])
    ordered([first[1] + 50_000_000, first[4], resume[1], final[1]])
    require(resume[3] == first[3] + 1 and final[2:4] == resume[2:4], "departure")
    require(row["waiter_ok"], "slow admission")
    if name == "immediate":
        require(first[4] == first[1] + 50_000_000 and resume[4] == 0, "immediate eligibility")
    else:
        require(resume[4] == 7 and resume[1] == final[1], "eligible after handover")
        ordered([row["sent_ns"], first[4], resume[1], row["target_ns"]])
    if name == "delayed":
        require(final == ["C", *resume[1:]] and "reuse_error" in row, "missed control")
        ordered([final[1], row["received_ns"], row["target_ns"]])
    else:
        require(final[0] == "N" and final[4] == final[1] + 50_000_000, "missing fresh grace")
        require(row["passed"] and row["announced"], "unanswered return")
        ordered([final[1], row["reuse_send_ns"], final[4]])


def recorded(file, reverse):
    with file.open() as stream:
        names = reversed(PINS) if reverse else PINS
        for line, name in zip(stream, names, strict=True):
            row = json.loads(line)
            verify(row, name)
            yield row


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.replay:
        rows = list(recorded(args.folder, args.reverse))
        for row in rows:
            print(row["name"], row["duration_ms"], row["passed"])
        raise SystemExit(int(any(not row["passed"] for row in rows)))
    require(__debug__ and os.sched_getaffinity(0) == {0, 1}, "CPUs 0 and 1")
    failed = False
    for name in (reversed(PINS) if args.reverse else PINS):
        row = run(args.folder.resolve()/name, name)
        print(json.dumps(row), flush=True)
        replay.clients(row)
        failed |= not row["passed"]
    raise SystemExit(int(failed))
