"""Count completed concurrent helper visits for the same publication."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
import json
from pathlib import Path
from unittest.mock import patch

from . import relay_marks
from ..gates import require

PIN = "e26ff075d337e41308b8fb825ffc438392a07cd3550585cad70c530cd7380fbe"


def replay(row):
    require("failure" not in row and row["server"] == PIN, "capture")
    require(row["peers"] == relay_marks.PEERS and row["checked"] == 3 * relay_marks.PEERS, "replies")
    begin, end = row["window"]
    require(0 < begin < end, "window")
    offers, first, intervals = {}, {}, []
    offsets, turns = defaultdict(dict), defaultdict(dict)
    for line in row["marks"]:
        kind, *fields = line.split()
        part, serial, *args = map(int, fields)
        require(0 <= part < 4 and serial > 0, "origin")
        if kind == "send":
            count, offset, start, sent = args
            key = part, serial, offset
            require(0 <= offset < count <= 4 and sent in (0, 1) and start > 0, "offer")
            require(key not in offers, "duplicate offer")
            offers[key] = start, sent
            offsets[part, serial][offset] = count
            continue
        offset, worker, sent, start, left, *visit = args
        key = part, serial, offset
        require(worker == (part + offset) % 4 and 0 < sent <= start, "route")
        if kind == "miss":
            require(not visit and left in (0, 129) and key not in first, "miss")
            first[key] = sent, start, "absent" if left else "empty"
            continue
        require(kind == "visit" and 0 <= left < 128, "visit")
        attempt, seat, finish = visit
        require(0 <= attempt < 8 and 0 <= seat < 128 and start < finish, "bounds")
        require(attempt not in turns[key], "duplicate visit")
        turns[key][attempt] = sent, start, finish
        if attempt == 0:
            require(key not in first, "duplicate first pop")
            first[key] = sent, start, left
        intervals.append((start, finish, worker, part, serial, seat))

    for (part, serial), group in offsets.items():
        require(group == {i: len(group) for i in range(len(group))}, "incomplete offer set")
        starts = [offers[part, serial, i][0] for i in range(len(group))]
        require(starts == sorted(starts), "donor send order")
    counts = Counter()
    for key, (sent, start, result) in sorted(first.items()):
        require(offers.get(key) == (sent, 1), "missing or refused send")
        counts["served" if isinstance(result, int) else result] += 1
        print("first pop", key, "send to pop ns", start - sent, "remaining", result)
    for key, group in turns.items():
        require(key in first and isinstance(first[key][2], int), "no first visit")
        require(sorted(group) == list(range(len(group))), "attempt sequence")
        last = 0
        for attempt in range(len(group)):
            sent, start, finish = group[attempt]
            require(sent == offers[key][0] and last <= start, "order")
            last = finish

    last, events = {}, []
    for start, finish, worker, part, serial, seat in sorted(intervals):
        for key in (worker, (part, seat)):
            require(start >= last.get(key, 0), "overlap")
            last[key] = finish
        if begin <= start and finish <= end:
            events.extend([(start, 1, part, serial), (finish, -1, part, serial)])
    live = Counter()
    peak = 0
    for _, delta, part, serial in sorted(events):
        live[part, serial] += delta
        peak = max(peak, live[part, serial])
    accepted = sum(sent for _, sent in offers.values())
    print("offers", len(offers), "accepted", accepted, "unobserved", accepted - len(first), sorted(counts.items()))
    print("complete visits", len(events) // 2, "peak for one publication", peak)
    return int(peak < 2)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.capture:
        with patch.object(relay_marks, "PIN", PIN):
            relay_marks.capture(args.path, args.capture.resolve())
    raise SystemExit(replay(json.loads(args.path.read_text())))
