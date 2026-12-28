"""Replay one handover per recorded waiter, keeping the deadline verdict separate."""
from argparse import ArgumentParser
from dataclasses import dataclass
import gzip
import json
from pathlib import Path
import subprocess

from . import seat_capture, turnover
from .. import dispatch, split
from ..gates import require

HERE = Path(__file__).resolve().parent
MODEL = HERE.parents[3] / "spec/vigil/refill_turnover.vigil"


@dataclass(frozen=True)
class Handover:
    start: int
    first: int
    owner: int
    verified: int
    closing: int
    shutdown: int
    eof: int
    freed: int
    accepted: int
    received: int
    old_seat: int
    new_seat: int
    port: int

    def vector(self):
        return self.start, self.first, self.owner, self.freed, self.accepted, self.received

    def marks(self, title, passed):
        # Normalize *before* flooring. Preserve mark order inside a tick.
        lines = [f'trace "{title}"', "  expect holds" if passed else "  expect violates admission"]
        for event, key, stamp in (("waiting", 1, self.start), ("suffix", 1, self.owner),
                                  ("peer_eof", 1, self.eof), ("released", self.old_seat, self.freed),
                                  ("assigned", self.new_seat, self.accepted), ("verified", 1, self.received)):
            lines.append(f"  {event}({key}) {(stamp - self.start) // split.MS}")
        return "\n".join(lines) + "\n"


def associate(row):
    trace = row["trace"]
    clients, waiter = trace["clients"], trace["waiter"]
    initial, final, original = {}, {}, []
    width = 8 // int(row["name"])
    for line in row["marks"]:
        remote, eof, rest = line.split(" ", 2)
        original.append(rest)
        port = int(remote)
        visit = turnover.Visit(*map(int, rest.split()))
        group = initial if visit.sequence == 0 else final
        require(0 < port <= 65535 and port not in group, "missing or duplicate port")
        require(visit.called == 0 or visit.accepted <= visit.called <= visit.start, "dispatch")
        group[port] = visit, int(eof)

    # Retain all prior clock, predecessor, announcement and client close checks.
    times, close_start, _ = turnover.associate(dict(row, marks=original))
    ports = {c["port"] for c in clients}
    require(len(ports) == 8 and waiter["port"] not in ports and set(final) == ports
            and set(initial) == ports | {waiter["port"]}, "client ports")
    require(len({(v.part, v.slot) for v, _ in final.values()}) == 8, "distinct occupied seats")

    def identity(v):
        return v.key(), v.previous, v.shutdown, v.freed, v.took, v.entered, v.got

    new, eof = initial[waiter["port"]]
    require(waiter["start"] <= new.took and waiter["connected"] <= new.head
            <= new.write <= waiter["received"], "waiter exchange")
    for client in clients:
        first, earlier_eof = initial[client["port"]]
        last, later_eof = final[client["port"]]
        require(identity(first) == identity(last) and earlier_eof == later_eof, "changed lifetime")
        require(client["sends"][0] <= first.head <= first.write <= client["replies"][0]
                and client["sends"][-1] <= last.called <= last.head <= last.write <= client["verified"][-1],
                "port exchange")
    owners = [c for c in clients if final[c["port"]][0].key() == (new.part, new.slot, new.previous)]
    require(len(owners) == 1, "ambiguous predecessor")
    owner, = owners
    prior, _ = final[owner["port"]]
    require(owner.get("announced") == [40] and owner["sends"][-1] == times[2]
            and prior.write == times[3] and new.accepted == times[10], "predecessor")
    require(max(close_start, new.shutdown) <= eof <= new.freed, "missing or misplaced EOF")
    return Handover(waiter["start"], times[1], times[2], owner["verified"][-1], close_start,
                    new.shutdown, eof, new.freed, new.accepted, waiter["received"],
                    prior.part * width + prior.slot + 1, new.part * width + new.slot + 1, owner["port"])


def records(path, reverse, pins=None):
    if pins is None:
        pins = seat_capture.PINS
    require(split.idle_slots.LIMIT * 10**9 == dispatch.LIMIT == 10**9, "changed deadline")
    with gzip.open(path, "rt") as stream:
        for line, (n, arm) in zip(stream, turnover.service.order(reverse), strict=True):
            row = json.loads(line)
            require("failure" not in row and (row["name"], row["arm"], row["sha256"]) ==
                    (n, arm, pins[arm]), "case or binary")
            require(min(row[k] for k in ("server_cpu_ms", "client_cpu_ms", "peak_kib")) > 0, "cost")
            parts = dispatch.path(row["trace"])
            require(parts["elapsed"] == round(row["waiter_ms"] * split.MS) and
                    row["passed"] is (parts["elapsed"] < dispatch.LIMIT), "deadline")
            if arm == "plain":
                require(not row["marks"], "unexpected marks")
            yield row, parts, associate(row) if arm == "marked" else None


def replay(path, reverse, trace=None):
    cases = list(records(path, reverse))
    marked = [(row, seat) for row, _, seat in cases if seat]
    verdicts = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "TurnoverSeat.lean",
         *(",".join(map(str, seat.vector())) for _, seat in marked)], text=True, timeout=60)
    require(verdicts.splitlines() == [str(int(row["passed"])) for row, _ in marked], "Lean deadline")
    if trace:
        with trace.open("x") as stream:
            for row, seat in marked:
                stream.write(seat.marks(f'{path.stem} watches {row["name"]}', row["passed"]))
    for row, parts, seat in cases:
        print(row["name"], row["arm"], row["passed"],
              *(round(row[k], 3) for k in ("server_cpu_ms", "client_cpu_ms", "peak_kib")),
              "first, excess sleep, response checks, waiter ms",
              *(round(t / split.MS, 3) for t in (parts["elapsed"] - parts["tail"], parts["excess"],
                                                 parts["reply"], parts["elapsed"])))
        if seat:
            print("seat", seat.new_seat, "owner, verified, shutdown, close start, EOF, freed, accepted ms",
                  *(round((t - seat.start) / split.MS, 6) for t in (seat.owner, seat.verified, seat.shutdown,
                                                                   seat.closing, seat.eof, seat.freed, seat.accepted)))
    return int(any(not row["passed"] for row, _, _ in cases))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--trace", type=Path)
    args = parser.parse_args()
    raise SystemExit(replay(args.file, args.reverse, args.trace))
