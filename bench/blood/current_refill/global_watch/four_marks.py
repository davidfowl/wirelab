"""Match every seat of a four-guest transfer before checking helper overlap."""
from unittest.mock import patch

from . import direct_marks
from ..gates import require

PIN = "69c8b0deff83a855beec1c9bfe54dcf0f09dec1581cc1feaae41e11e178f28c2"


def replay(row):
    require(PIN and row["server"] == PIN and "failure" not in row, "capture")
    offers, accepted, served = {}, {}, {}
    projected = []
    for line in row["marks"]:
        kind, *fields = line.split()
        part, serial, *args = map(int, fields)
        if kind == "send":
            count, offset, start, sent, *seats = args
            key = part, serial, offset
            require(key not in offers, "duplicate offer")
            require(len(seats) == len(set(seats)) == 4 and all(0 <= n < 128 for n in seats),
                    "offered seats")
            offers[key] = seats
            if sent:
                accepted[key] = seats
            projected.append(f"send {part} {serial} {count} {offset} {start} {sent} {seats[0]}")
        elif kind == "direct":
            offset, worker, sent, start, attempt, seat, finish = args
            key = part, serial, offset
            group = served.setdefault(key, {})
            require(0 <= attempt < 4 and attempt not in group, "direct attempt")
            group[attempt] = seat
            # Use the old first-guest schema. Depth zero is a placeholder
            # for all four direct visits. Only borrowed visits sample depth.
            route = f"{part} {serial} {offset} {worker} {sent} {start}"
            if attempt == 0:
                projected.append(f"direct {route} {seat} {finish}")
            else:
                projected.append(f"visit {route} 0 {attempt} {seat} {finish}")
        else:
            require(kind == "visit" and len(args) == 8 and 4 <= args[5] < 8, "borrow attempt")
            projected.append(line)

    # Log writes can arrive out of order. Match by packet and pop index.
    require(served.keys() == accepted.keys(), "unmatched packet")
    removed = set()
    for key, seats in sorted(offers.items()):
        part, serial, offset = key
        previous = part, serial, offset - 1
        if offset and previous not in accepted:
            require(offers.get(previous) == seats, "refused seats")
        identities = {(part, serial, seat) for seat in seats}
        require(removed.isdisjoint(identities), "already transferred")
        if key in accepted:
            require(served[key] == dict(enumerate(seats)), "unmatched guests")
            removed.update(identities)

    # Preserve the earlier route, chronology, packet contiguity, exclusive
    # ownership and same-publication witness on the original time window.
    with patch.object(direct_marks, "PIN", PIN):
        return direct_marks.replay(dict(row, marks=projected))
