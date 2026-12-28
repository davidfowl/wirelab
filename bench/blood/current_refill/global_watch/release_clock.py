"""Identify the actual predecessor and observed drain branch without regrading the wait."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
from unittest.mock import patch

from . import eighth, release_capture, turnover
from ..gates import require

HERE = Path(__file__).resolve().parent
MODEL = HERE.parents[3] / "spec/vigil/refill_edge.vigil"
MS = 1_000_000


def release(row):
    ports = row["ports"]
    closes = dict(row["closes"])
    require(len(ports) == len(set(ports)) == len(row["closes"]) == 9 and set(closes) == set(ports),
            "connection identities")
    visits = {}
    for line in row["marks"]:
        begin, limit, timer, probe, port, eof, *fields = map(int, line.split())
        v = turnover.Visit(*fields)
        require(0 < port <= 65535 and port not in visits and probe in (0, 1), "port or path")
        require(v.sequence == 0 and v.count == 1 and 0 < v.took <= v.entered <= v.got <= v.accepted
                <= v.start <= v.head <= v.write <= v.done, "visit")
        require(0 <= v.part < int(row["name"]) and 0 <= v.slot < 8 // int(row["name"]), "seat")
        visits[port] = v, begin, limit, timer, eof
    require(set(visits) == set(ports), "port coverage")
    incumbents = [visits[p][0] for p in ports[:-1]]
    require(len({(v.part, v.slot) for v in incumbents}) == 8 and
            all(v.write <= row["filled"] for v in incumbents), "initial occupancy")
    v, begin, limit, timer, eof = visits[ports[-1]]
    require((v.part, v.slot, v.previous) == incumbents[-1].key(), "wrong predecessor")
    require(row["suffix"] <= begin <= v.shutdown <= v.freed <= v.took and v.write <= row["verified"],
            "handover order")
    require(begin > 0 and limit == begin + 100 * MS, "drain deadline")
    require(min(timer, eof) == 0 and max(timer, eof) > 0, "need exactly one observed branch")
    require(not timer or timer >= limit, "early expiry")
    require(v.shutdown <= (timer or eof) <= v.freed, "release clock")
    close = closes[ports[-2]]
    if row["prompt"]:
        require(row["eof"] <= close <= row["closed"], "prompt close")
    else:
        require(close >= row["verified"], "held open")
    require(not eof or close <= eof, "read before client close")
    return (2 if timer else 1, begin, limit, timer or eof, v.freed), v.accepted


def project(row, vector):
    kind, begin, limit, decision, freed = vector
    start = row["start"]
    marks = [("drain_wait", start), ("drain_arm", begin)]
    if kind == 2:
        marks.extend([("drain_due", limit), ("drain_expired", decision)])
    else:
        marks.append(("read_zero", decision))
    marks.extend([("drain_free", freed), ("drain_verified", row["verified"])])
    name = "prompt" if row["prompt"] else "held"
    expect = "holds" if row["passed"] else "violates drain_admission"
    return (f'trace "watches {row["name"]} {name}"\n  expect {expect}\n' +
            "".join(f"  {event}(1) {(stamp - start) // MS}\n" for event, stamp in marks))


def replay(path, reverse, trace=None):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    require(eighth.NEAR == 925 * MS, "changed suffix schedule")
    with patch.object(eighth, "PINS", release_capture.PINS):
        status = eighth.review(rows, reverse, True)
    observations = [release(row) for row in rows]
    verdicts = subprocess.check_output(
        ["lean", "-DwarningAsError=true", "--run", HERE / "ReleaseClock.lean",
         *(",".join(map(str, v)) for v, _ in observations)], text=True, timeout=60)
    require(verdicts.splitlines() == ["timer" if v[0] == 2 else "eof" for v, _ in observations],
            "Lean release decision")
    if trace:
        with trace.open("x") as out:
            for row, (vector, _) in zip(rows, observations, strict=True):
                out.write(project(row, vector))
    for row, (v, accepted) in zip(rows, observations, strict=True):
        kind, begin, _, decision, freed = v
        print(row["name"], "prompt" if row["prompt"] else "held", "timer" if kind == 2 else "eof",
              "drain, release, accept, verify, total ms",
              *((end - start) / MS for end, start in ((decision, begin), (freed, decision),
                 (accepted, freed), (row["verified"], accepted), (row["verified"], row["start"]))),
              row["passed"])
    return status


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--reverse", action="store_true")
    parser.add_argument("--trace", type=Path)
    raise SystemExit(replay(**vars(parser.parse_args())))
