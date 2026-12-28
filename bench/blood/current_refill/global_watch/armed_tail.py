"""Verify two-way EOF observations and grade the exact predecessor's deadline."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess

from . import armed_tail_capture as capture, turnover_seat as seat
from ..gates import require


def clients(row):
    """Match every announced final reply, including those that did not free the waiter's seat."""
    trace = row["trace"]
    owners = {c["port"]: c for c in trace["clients"]}
    ports = set(owners) | {trace["waiter"]["port"]}
    require(len(ports) == 9, "original ports")
    reads = {port: (begin, end, size) for port, begin, end, size in row["reads"]}
    closes = {port: (begin, end) for port, begin, end in row["closes"]}
    require(len(closes) == len(row["closes"]) and all(0 < a <= b for a, b in closes.values()), "closes")
    require(len(reads) == len(row["reads"]) and reads and
            reads.keys() == {p for p, c in owners.items() if c.get("announced")}, "EOF coverage")
    paths = {}
    for port, c in owners.items():
        if port not in reads:
            require(not c.get("reconnected"), "unexpected reconnect")
            continue
        require(c["announced"] == [40] and len(c["reconnected"]) == 1, "closing request")
        number, new = c["reconnected"][0]
        require(number == 40 and new not in ports and port in closes, "reconnect identity")
        ports.add(new)
        begin, end, size = reads[port]
        before, after = closes[port]
        verified = c["verified"][-1]
        require(size == 0 and verified <= begin <= end <= before <= after <= c["replies"][-1],
                "client EOF order")
        paths[port] = verified, begin, end, before, after
    require(ports == closes.keys(), "close coverage")
    return paths


def vector(view, paths):
    verified, begin, end, before, after = paths[view.port]
    require((verified, before) == (view.verified, view.closing) and before <= view.eof, "owner clocks")
    return (view.start, verified, begin, end, before, after, view.eof, view.freed, view.accepted, view.received)


def project(title, view, clocks, passed):
    _, verified, _, end, before, after, *_ = clocks
    events = [(view.start, "waiting", 1), (view.owner, "suffix", 1),
              (verified, "closing_reply", 1), (end, "client_eof", 1),
              (before, "close_started", 1), (after, "close_returned", 1),
              (view.eof, "peer_eof", 1), (view.freed, "released", view.old_seat),
              (view.accepted, "assigned", view.new_seat), (view.received, "verified", 1)]
    verdict = "holds" if passed else "violates admission"
    body = "".join(f"  {name}({key}) {(at-view.start)//1_000_000}\n"
                   for at, name, key in sorted(events, key=lambda e: e[0]))
    return f'trace "{title}"\n  expect {verdict}\n' + body


def replay(path, reverse, trace=None):
    vectors, expected, marks = [], [], []
    failed = False
    for row, parts, view in seat.records(path, reverse, capture.PINS):
        paths = clients(row)
        failed |= not row["passed"]
        print(row["name"], row["arm"], "closures", len(paths), "first attempt, wait ms",
              (parts["elapsed"]-parts["tail"])/1e6, row["waiter_ms"])
        if view:
            clocks = vector(view, paths)
            vectors.append(",".join(map(str, clocks)))
            expected.append("lateEOF" if view.eof - view.start >= 10**9 else
                            "timely" if row["passed"] else "lateReply")
            marks.append(project(f'armed tail {row["name"]}', view, clocks, row["passed"]))
            print("closing reply, read start, EOF, close start/end, server EOF, release, accept, waiter ms",
                  *((t-view.start)/1e6 for t in clocks[1:]))
    actual = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                      seat.HERE / "ArmedTail.lean", *vectors], text=True, timeout=30)
    require(actual.splitlines() == expected, "Lean verdict")
    if trace:
        with trace.open("x") as out:
            out.writelines(marks)
    return int(failed)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--trace", type=Path)
    raise SystemExit(replay(**vars(parser.parse_args())))
