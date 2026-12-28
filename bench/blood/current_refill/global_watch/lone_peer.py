"""Check whether a second client finishes while the lone continuation is held."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic_ns as clock, sleep

from tests.library.idle_slots import Client, GET
from tests.server.admission.handover.run import listener
from . import public, move_replay
from ..gates import require

PINS = dict(normal="26417bc2e8a4310b8308f45df23349f6c1ff2bcacabe3ebbdd89f34a88907874", late="a07c3029e25c7d9f3f3dafc09fb8f38eeffefaa7d6f62f3dd5b5cf85ea85ff6a")


def capture(path, binaries, *, before_reuse=None):
    with path.open("x") as out:
        for (mode, pin), binary in zip(PINS.items(), binaries, strict=True):
            row = dict(mode=mode, sha256=pin)
            with public.hosts(binary.resolve(), pin) as apps, TemporaryFile() as log:
                try:
                    with listener(str(apps["1"]), output=log) as (_, port), Client(port) as a, Client(port) as b:
                        b.get()
                        a.get(GET + b"G")
                        sleep(.05)
                        row["suffix"] = clock()
                        a.peer.sendall(GET[1:])
                        while b"hold " not in os.pread(log.fileno(), 65536, 0):
                            require(clock() - row["suffix"] < 1_000_000_000, "no hold")
                            sleep(.001)
                        row["send"] = clock()
                        b.get()
                        row["verified"] = clock()
                        a.reply()
                        row["done"] = clock()
                        if before_reuse is not None:
                            before_reuse(log, row)
                        b.get()
                        a.get()
                        row["reuse"] = clock()
                        sleep(.02)
                except (ValueError, AssertionError, RuntimeError, OSError) as error:
                    row["failure"] = repr(error)
                row["marks"] = os.pread(log.fileno(), 65536, 0).decode().splitlines()
            print(json.dumps(row), file=out, flush=True)


def check(row, mode):
    def held_visit(visits):
        (first,) = [m for m in visits if m[6] == 1 and m[3] == 4]
        require(first[2] == 50001 and first[13:] == [1, 0, 1, 1, 0, 0, 0, 1], "omitted hint")
        return first

    return progress(row, mode, PINS, held_visit, "lone")


def progress(row, mode, pins, held_visit, title):
    require("failure" not in row and (row["mode"], row["sha256"]) == (mode, pins[mode]), "case or failure")
    marks = [m.split() for m in row["marks"]]
    (held,) = [int(m[1]) for m in marks if m[0] == "hold"]
    (resume,) = [int(m[1]) for m in marks if m[0] == "resume"]
    require(move_replay.ordered([row["suffix"], held, row["send"], resume, row["done"], row["reuse"]])
            and resume - held >= 200_000_000, "held interval")
    require(move_replay.ordered([row["send"], row["verified"], row["done"]]), "second client")
    visits = [list(map(int, m[1:])) for m in marks if m[0] == "visit" and m[8] == "1"]
    identities = {m[4] for m in visits}
    require(len(identities) == 2 and sorted((m[4], m[6]) for m in visits) ==
            sorted((a, i) for a in identities for i in range(3)), "six replies")
    first = held_visit(visits)
    require(row["suffix"] <= first[9] <= held and resume <= first[10] <= first[11] <= row["done"], "held visit")
    (second,) = [m for m in visits if m[6] == 1 and m[4] != first[4]]
    require(row["send"] <= second[9] <= second[10] <= second[11] <= row["verified"], "peer service")
    timely = row["verified"] < resume
    print(mode, (row["verified"] - row["send"]) / 1e6, timely)
    events = [(held, "lone_hold"), (row["send"], "second_ready"), (row["verified"], "second_ok"),
              (resume, "lone_resume")]
    expected = "holds" if timely else "violates independent_reply"
    trace = f'trace "{title} {mode}"\n  expect {expected}\n' + "".join(
        f'  {event}(1) {stamp-held}\n' for stamp, event in sorted(events, key=lambda pair: pair[0]))
    return trace, timely


def replay(path, trace=None):
    rows = map(json.loads, path.read_text().splitlines())
    results = [check(r, mode) for r, mode in zip(rows, PINS, strict=True)]
    if trace:
        with trace.open("x") as out:
            out.writelines(data for data, _ in results)
    return int([ok for _, ok in results] != [True, False])


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path, nargs=2)
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    if args.capture:
        capture(args.path, args.capture)
    raise SystemExit(replay(args.path, args.trace))
