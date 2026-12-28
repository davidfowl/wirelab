"""Join transfers to first visits and retain the fanout overlap check."""
from argparse import ArgumentParser
import json
from pathlib import Path
from unittest.mock import patch

from . import fan_marks, relay_marks
from ..gates import require

PIN = "f420955de97783398350f26d0c517f8c84f901a1075125b4cc855cf650e187ce"


def replay(row):
    accepted, served, projected = {}, {}, []
    offered, visits = {}, []
    for line in row["marks"]:
        kind, *fields = line.split()
        part, serial, *args = map(int, fields)
        if kind == "send":
            count, offset, start, sent, seat = args
            require(0 <= seat < 128, "offered seat")
            offered[part, serial, offset] = seat
            if sent:
                accepted[part, serial, offset] = seat
            projected.append(line.rsplit(" ", 1)[0])
            continue
        if kind == "direct":
            offset, worker, sent, start, seat, finish = args
            served[part, serial, offset] = seat
            # The inbox is now empty of this transfer. Zero is a
            # placeholder in the old depth column, not a watch sample.
            projected.append(f"visit {part} {serial} {offset} {worker} {sent} {start} 0 0 {seat} {finish}")
        else:
            require(kind == "visit" and len(args) == 8 and args[5] > 0, "borrow attempt")
            offset, worker, sent, start, _, _, seat, finish = args
            projected.append(line)
        visits.append((start, worker, (part, serial, offset)))
    # One worker finishes a packet before receiving another. Even
    # disjoint intervals cannot interleave two packets on that worker.
    current, finished = {}, set()
    for _, worker, key in sorted(visits):
        if worker in current and current[worker] != key:
            finished.add(current[worker])
        require(key not in finished, "interleaved packets")
        current[worker] = key
    require(accepted == served, "unmatched guest")
    removed = set()
    for key, seat in sorted(offered.items()):
        part, serial, offset = key
        previous = part, serial, offset - 1
        if offset and previous not in accepted:
            require(offered.get(previous) == seat, "refused seat")
        identity = part, serial, seat
        require(identity not in removed, "already transferred")
        if key in accepted:
            removed.add(identity)
    with patch.object(fan_marks, "PIN", PIN):
        return fan_marks.replay(dict(row, marks=projected))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        with patch.object(relay_marks, "PIN", PIN):
            relay_marks.capture(args.path, args.capture.resolve())
    raise SystemExit(replay(json.loads(args.path.read_text())))
