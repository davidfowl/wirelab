"""Replay a publication to a common inbox with no fixed receiving worker."""
from collections import Counter, defaultdict

from . import relay_marks
from ..gates import require

PIN = "699a3fb6bd8ef30dc51a53317d486822fd665f0cf649462c7f2cbfce00eb9cd5"


def replay(row):
    require(PIN and "failure" not in row and row["server"] == PIN, "capture")
    require(row["peers"] == relay_marks.PEERS and row["checked"] == 3 * relay_marks.PEERS, "replies")
    begin, end = row["window"]
    require(0 < begin < end, "window")
    groups, served = defaultdict(dict), {}
    for line in row["marks"]:
        kind, *fields = line.split()
        part, serial, *args = map(int, fields)
        require(0 <= part < 4 and serial > 0, "origin")
        if kind == "send":
            limit, offset, stamp, sent, seat = args
            require(limit in (4, 8, 12, 16) and 0 <= offset < limit, "offer bound")
            require(stamp > 0 and sent in (0, 1) and 0 <= seat < 128, "offer")
            group = groups[part, serial]
            require(offset not in group, "duplicate offer")
            group[offset] = limit, stamp, sent, seat
        else:
            require(kind == "direct", "unexpected mark")
            offset, worker, stamp, start, seat, finish = args
            require(0 <= worker < 4 and 0 < stamp <= start < finish, "visit")
            key = part, serial, offset
            require(key not in served, "duplicate visit")
            served[key] = stamp, seat, worker, start, finish

    # Donors emit marks after the send. A receiver can log its visit first.
    # The next offer by this donor requires the previous one to have succeeded.
    accepted, last_send = {}, {}
    for (part, serial), group in sorted(groups.items()):
        require(sorted(group) == list(range(len(group))), "offset sequence")
        limit = group[0][0]
        seats = set()
        for i in range(len(group)):
            bound, stamp, sent, seat = group[i]
            require(bound == limit, "changed limit")
            require(stamp >= last_send.get(part, 0), "donor send order")
            last_send[part] = stamp
            require(seat not in seats, "already transferred")
            seats.add(seat)
            if sent:
                accepted[part, serial, i] = stamp, seat
            else:
                require(i + 1 == len(group), "continued after refusal")
        require(len(group) == limit or not group[len(group) - 1][2], "incomplete publication")

    require(accepted.keys() == served.keys(), "missing or refused transfer")
    intervals, events = [], []
    for key, (stamp, seat, worker, start, finish) in served.items():
        require((stamp, seat) == accepted[key], "unmatched guest")
        part, serial, _ = key
        intervals.append((start, finish, worker, part, seat))
        if begin <= start and finish <= end:
            events.extend([(start, 1, part, serial), (finish, -1, part, serial)])

    # Exclusive ownership applies even outside the staged window.
    last = {}
    for start, finish, worker, part, seat in sorted(intervals):
        for owner in (worker, (part, seat)):
            require(last.get(owner, 0) <= start, "overlap")
            last[owner] = finish

    # Half-open intervals. Concurrent visits on different publications
    # do not satisfy the original fanout witness.
    live, peak = Counter(), 0
    for _, delta, part, serial in sorted(events):
        live[part, serial] += delta
        peak = max(peak, live[part, serial])
    print("offers", sum(map(len, groups.values())), "accepted", len(accepted), "visits", len(served))
    print("complete visits", len(events) // 2, "peak for one publication", peak)
    return int(peak < 2)
