"""Require two observed guard visits and peer progress before either held worker resumes."""
from argparse import ArgumentParser
import json
from pathlib import Path
from unittest.mock import patch

from . import lone_peer
from .move_replay import MS, ordered
from ..gates import require

NATURAL = {
    "fixed": "7e66f81a2d81958f966effd0a361bb9af7163bbcca620e12be700fd58c26be87",
    "quiet": "c2edfbf07412b3846c49c2c88dcc52425e3af7913e3354dcc125fdb5383d03cf",
    "quiet-late": "2aab1bb5c6cfcdad44c0d52b9827ac1c31787a462322a37a17f66d4839907975",
    "fixed-late": "ecc5cc21ede49ad5cbd59deaeafb1e35a4a5c4544a42522b7a7ebc6711afefbd",
}
FORCED = {
    "fixed": "66627b1ded5c19d384d15364b9b9d3e3e9441f8ea02d6b97a4bd970ba1ccb9af",
    "quiet": "debf392436ae77d8f5b8debb6263737ce1a3961ac5398a3ff2c91a7393b11909",
    "quiet-late": "b76a564728061fa8af6546943a86c9ce772aefb33c4b23caa2f235f4d69f3794",
    "fixed-late": "fbc9e8e93577b2446f46f0ba9ec7e021afe182e5278b200a98b57c2a3918458f",
}


def plan(force, reverse):
    pins = FORCED if force else NATURAL
    require(len(pins) == 4, "incomplete build list")
    return dict(reversed(pins.items())) if reverse else pins


def check(row, name, pin):
    require((row["mode"], row["sha256"]) == (name, pin), "order or build")
    require("failure" not in row, row.get("failure"))
    marks = {}
    for line in row["marks"]:
        event, *args = line.split()
        require(event in {"begin", "resume", "hold", "awake", "got", "look", "offer", "retry"}, "mark")
        marks.setdefault(event, []).append(tuple(map(int, args)))

    (published, start), = marks["begin"]
    (resume,), = marks["resume"]
    (held,), = marks["hold"]
    (awake,), = marks["awake"]
    (offer,) = [at for stamp, at in marks["offer"] if stamp == published]
    send, verified = row["send"], row["verified"]
    end = min(resume, awake)
    overlap = max(start, held)
    require(ordered([row["suffix"], published, start, send, end]) and send < end and
            ordered([published + MS, offer, held, send]), "offer and hold")
    require(resume - start >= 200 * MS and awake - held >= 200 * MS, "short hold")
    require(ordered([send, verified, row["done"], row["reuse"]]) and resume <= row["done"], "replies")
    timely = verified < end
    retry = [r for r in marks.get("retry", []) if r[0] == published]
    times = None
    if name.endswith("-late"):
        require(not retry and not timely, "delayed retry control")
        (got,) = [at for stamp, at in marks["got"] if stamp == published]
        require(end <= got <= verified, "held worker recovery")
    else:
        (_, seen, at, returned), = retry
        require(seen == offer and at >= offer + MS and held <= at <= returned, "retry stamp")
        (got,) = [t for stamp, t in marks["got"] if stamp == returned]
        require(ordered([returned, got, verified]) and any(
            returned <= look <= got for look, in marks.get("look", [])), "worker acquisition")
        require(timely, "second client missed hold")
        times = (published, offer, at)
    events = [(overlap, "lone_hold"), (send, "second_ready"), (verified, "second_ok"), (end, "lone_resume")]
    verdict = "holds" if timely else "violates independent_reply"
    trace = f'trace "retry {name}"\n  expect {verdict}\n' + "".join(
        f"  {event}(1) {stamp-overlap}\n" for stamp, event in sorted(events))
    return times, trace


def replay(path, pins, trace=None):
    failed = False
    traces = []
    for name, row in zip(pins, map(json.loads, path.read_text().splitlines()), strict=True):
        try:
            times, snippet = check(row, name, pins[name])
        except (ValueError, KeyError) as error:
            failed = True
            print(name, error)
            continue
        traces.append(snippet)
        print(name, "retry ms", None if times is None else (times[2]-times[0])/MS,
              "peer ms", (row["verified"]-row["send"])/MS)
    if trace and not failed:
        with trace.open("x") as stream:
            stream.writelines(traces)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    pins = plan(args.force, args.reverse)
    if args.capture:
        with patch.object(lone_peer, "PINS", pins):
            lone_peer.capture(args.path, [args.capture / name for name in pins])
    raise SystemExit(replay(args.path, pins, args.trace))
