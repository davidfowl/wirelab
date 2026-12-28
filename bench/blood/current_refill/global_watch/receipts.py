"""Follow a routed hint from publication through its first pop and service."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
from unittest.mock import patch

from . import relay_marks, relay_route, route_marks
from ..gates import require
from ..switch_build import change

PIN = "b8262c63d41f8b4cfac769fefafe1da3cd819c666fb051e28dbe7f1eeb82815e"


def instrument(src):
    for name in ("priv fn donor<", "priv fn with_hints("):
        line, = (line for line in src.splitlines() if line.startswith(name))
        src = change(src, line, change(line, " needs { ", " needs { std.sys.Stdio, "))
    before, donor = src.split("priv fn donor<")
    donor = change(donor, "    start_watch(listener, options)", """    let serial: u64 = 0
    start_watch(listener, options)""")
    donor = change(donor, "    while true {", "    while true {\n        serial += 1")
    donor = change(donor, "move watch, part, hints)", "move watch, part, hints, serial)")
    src = before + "priv fn donor<" + donor
    src = change(src, "RelayHint>) -> Step", "RelayHint>, serial: u64) -> Step")
    src = change(src, "parent: u64, sender: u64 }", "parent: u64, sender: u64, serial: u64 }")
    src = change(src, "parent: u64, sender: u64) {",
                 "parent: u64, sender: u64, serial: u64) needs { std.sys.Stdio } {")
    src = change(src, "offer_relay(hints, part, count, 0, 4)", "offer_relay(hints, part, count, 0, 4, serial)")
    src = change(src, "left), hint.budget, worker)", "left), hint.budget, worker, hint.serial)")
    src = change(src, "let _ = hints.try_send(RelayHint { part, budget: count, parent, sender })",
                 r"""let msg = RelayHint { part, budget: count, parent, sender, serial }
        let sent: u64 = if (hints.try_send(msg)) is .Err(_) { 0 } else { 1 }
        std.sys.Stdio.write_out("send $part $serial $sender $parent $count $sent\n") ?? ()""")
    # The room holds 128 guests at most. Distinguish an absent watch
    # only on the early return path where no budget can be computed.
    before, body = src.split("priv fn borrow_ready(")
    body = change(body, "let empty: u64 = 0", "let empty: u64 = 129")
    body = change(body, "        let .Some(guest) = move next else { return }",
                  r"""        let serial = hint.serial
        let part = hint.part
        let sender = hint.sender
        let .Some(guest) = move next else {
            if attempt == 0 { std.sys.Stdio.write_out("pop $part $serial $sender $worker 0 $left\n") ?? () }
            return
        }
        if attempt == 0 { std.sys.Stdio.write_out("pop $part $serial $sender $worker 1 $left\n") ?? () }""")
    body = change(body, "        let part = hint.part\n        let remaining", "        let remaining")
    body = change(body, "        let sender = hint.sender\n        let start", "        let start")
    body = change(body, '"$sender $worker', '"visit $serial $sender $worker')
    return before + "priv fn borrow_ready(" + body


def build(binary):
    original = relay_route.stamp
    with patch.object(relay_route, "stamp", lambda src: instrument(original(src))):
        relay_route.build(binary, marked=True)


def replay(row):
    require("failure" not in row, row.get("failure", "capture"))
    sends, pops, visits = {}, {}, {}
    plain = []
    for line in row["marks"]:
        kind, *fields = line.split()
        if kind == "visit":
            serial, sender, worker, part, seat, parent, budget, attempt, start, end = map(int, fields)
            group = visits.setdefault((part, serial, sender), {})
            require(attempt not in group, "duplicate visit")
            group[attempt] = (worker, parent, budget, start, end)
            plain.append(" ".join(fields[1:]))
            continue
        part, serial, sender, a, b, c = map(int, fields)
        require(kind in ("send", "pop"), "event")
        key = part, serial, sender
        table = sends if kind == "send" else pops
        require(key not in table, "duplicate " + kind)
        table[key] = a, b, c

    require(visits.keys() <= pops.keys() <= sends.keys(), "missing mark")
    expected = {}
    totals = Counter()
    for key, (parent, budget, sent) in sends.items():
        part, serial, sender = key
        require(0 <= part < 4 and serial > 0 and 0 <= sender <= 4, "identity")
        require(1 <= budget <= 4 and sent in (0, 1), "offer")
        direct = sender == 4
        require((parent == 0) if direct else (budget < parent <= 4), "allowance")
        label = "direct" if direct else "successor"
        if not sent:
            require(key not in pops, "refused but received")
            totals[label, "refused"] += 1
            continue
        if key not in pops:
            totals[label, "unobserved"] += 1
            continue
        worker, taken, left = pops[key]
        require(worker == (part if direct else relay_route.neighbor(sender)), "recipient")
        if not taken:
            require(left in (0, 129) and key not in visits, "empty pop")
            totals[label, "absent" if left else "empty"] += 1
            continue
        require(taken == 1 and 0 <= left < 128, "remaining")
        child = min(budget - 1, left // 8)
        if child:
            destination = part, serial, worker
            require(destination not in expected, "second parent")
            expected[destination] = budget, child
        group = visits.get(key, {})
        require(sorted(group) == list(range(len(group))), "visit gap")
        last = 0
        for attempt in range(len(group)):
            owner, prior, allowance, start, end = group[attempt]
            require((owner, prior, allowance) == (worker, parent, budget), "visit identity")
            require(last <= start, "visit order")
            last = end
        totals[label, "served" if group else "unfinished"] += 1

    actual = {key: value[:2] for key, value in sends.items() if key[2] != 4}
    require(expected == actual, "successor mismatch")
    print("whole capture", sorted(totals.items()))
    with patch.object(route_marks, "PIN", PIN):
        return route_marks.replay(dict(row, marks=plain))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--build", action="store_true")
    mode.add_argument("--capture", type=Path)
    args = parser.parse_args()
    if args.build:
        build(args.path)
    else:
        if args.capture:
            with patch.object(relay_marks, "PIN", PIN):
                relay_marks.capture(args.path, args.capture.resolve())
        raise SystemExit(replay(json.loads(args.path.read_text())))
