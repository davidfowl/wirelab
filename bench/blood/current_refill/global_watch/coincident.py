"""Overlap of client wake overruns and exchanges before the last split suffix."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from dataclasses import dataclass
import gzip
from io import StringIO
import json
from pathlib import Path
from statistics import median
import subprocess

from . import eight_split, public, vacancy_gate
from .. import dispatch
from ..gates import require

HERE = Path(__file__).resolve().parent
MS, LIMIT = dispatch.MS, dispatch.LIMIT
PINS = {
    "eight": eight_split.PINS,
    "armed-move": public.pins(vacancy_gate.ARMED_MOVE),
    "armed-pressure": public.pins(vacancy_gate.ARMED_PRESSURE),
    "one-buffer": public.pins(vacancy_gate.ONE_BUFFER),
}


def simultaneous(streams, since=0):
    """Partition time covered by every stream, counting each instant once."""
    edges = []
    for peer, intervals in enumerate(streams):
        prior = 0
        for begin, end, kind in intervals:
            require(prior <= begin <= end and kind in ("exchange", "wake"), "overlapping client phases")
            prior = end
            if begin != end:
                # Half-open intervals. Remove before inserting on a tie.
                edges.extend(((begin, 1, peer, kind), (end, 0, peer, kind)))
    spans, live, previous = Counter(), {}, 0
    for stamp, opening, peer, kind in sorted(edges):
        if len(live) == len(streams) and stamp > max(previous, since):
            kinds = set(live.values())
            bucket = next(iter(kinds)) if len(kinds) == 1 else "mixed"
            spans[bucket] += stamp - max(previous, since)
        if opening:
            live[peer] = kind
        else:
            require(live.pop(peer) == kind, "phase mismatch")
        previous = stamp
    return spans


@dataclass(frozen=True)
class Wave:
    name: str
    elapsed: int
    paths: tuple[tuple[int, int, int], ...]
    common: int
    exchange: int
    wake: int
    during_wait: int

    @property
    def first(self):
        return min(t for t, _, _ in self.paths)

    def shorter(self, percent):
        # One saving per path. Round available savings down to whole ns.
        require(0 <= percent <= 100, "percentage")
        return min(t - x * percent // 100 for t, x, _ in self.paths)

    def minima(self):
        return (self.first - self.common,
                min(t - x for t, x, w in self.paths),
                min(t - w for t, x, w in self.paths))

    def vector(self):
        return " ".join(map(str, [self.common, *(n for path in self.paths for n in path)]))


def analyze(name, row):
    trace = row["trace"]
    timing = dispatch.path(trace)
    start = trace["waiter"]["start"]
    require(row["passed"] is (timing["elapsed"] < LIMIT)
            and timing["elapsed"] == round(row["waiter_ms"] * MS), "changed grade")
    streams, paths = [], []
    for peer in trace["clients"]:
        seq = []
        sent, verified = peer["sends"], peer["verified"]
        for i, (begin, end) in enumerate(peer["sleep"][:-1]):
            require(sent[i+1] <= peer["sent"][i] <= verified[i] <= peer["replies"][i+1]
                    <= begin <= begin + 30 * MS <= end <= sent[i+2], "clock order")
            seq.extend(((sent[i+1], verified[i], "exchange"), (begin + 30 * MS, end, "wake")))
        require(len(seq) == 78, "missing exchange")
        exchange = sum(b - a for a, b, kind in seq if kind == "exchange")
        wake = sum(b - a for a, b, kind in seq if kind == "wake")
        require(exchange + wake + 39 * 30 * MS <= sent[-1] - sent[1], "double count")
        paths.append((sent[-1] - start, exchange, wake))
        streams.append(seq)
    require(len(paths) == 8 and min(t for t, _, _ in paths) == timing["elapsed"] - timing["tail"],
            "first suffix")
    spans = simultaneous(streams)
    return Wave(name, timing["elapsed"], tuple(paths), sum(spans.values()), spans["exchange"],
                spans["wake"], sum(simultaneous(streams, since=start).values()))


def load():
    waves, ordinary = [], defaultdict(list)
    for stem, pins in PINS.items():
        for reverse, suffix in enumerate(("", "-reverse")):
            path = HERE / f"{stem}-split{suffix}.jsonl.gz"
            # Retain original pins, launch order, clocks, reply and deadline checks.
            with redirect_stdout(StringIO()):
                status = (eight_split.replay(path, reverse) if stem == "eight"
                          else dispatch.replay(path, reverse, pins))
            with gzip.open(path, "rt") as stream:
                rows = list(map(json.loads, stream))
            require(status == int(any(not row["passed"] for row in rows)), "replay disagreement")
            for row in rows:
                name = row["name"] if stem == "eight" else stem
                if "trace" in row:
                    waves.append(analyze(name, row))
                else:
                    ordinary[name].append(row["passed"])
    return waves, ordinary


def cross_check(waves):
    vectors = "".join(w.vector() + "\n" for w in waves)
    out = subprocess.check_output(["lean", "-DwarningAsError=true", "--run", HERE / "Coincident.lean"],
                                  input=vectors, text=True, timeout=45)
    require([tuple(map(int, line.split())) for line in out.splitlines()] == [w.minima() for w in waves],
            "Lean minima")


def sensitivity(waves):
    late = [w for w in waves if w.first >= LIMIT]
    return [sum(w.shorter(p) < LIMIT for w in late) for p in (10, 25, 50, 100)]


def totals(waves):
    late = [w for w in waves if w.first >= LIMIT]
    return (len(waves), sum(w.elapsed >= LIMIT for w in waves), len(late),
            *(sum(w.minima()[i] >= LIMIT for w in late) for i in range(3)))


if __name__ == "__main__":
    waves, ordinary = load()
    cross_check(waves)
    print("build ordinary ordinary-miss traced traced-miss late still-late-after-removing-common/exchange/wake")
    for name, grades in ordinary.items():
        print(name, len(grades), grades.count(False), *totals([w for w in waves if w.name == name]))
    print("all traced", *totals(waves))
    print("late attempts moved below one second at 10/25/50/100 percent", *sensitivity(waves))
    late = [w for w in waves if w.first >= LIMIT]
    print("late attempts moved below one second removing only post-start overlap",
          sum(w.first - w.during_wait < LIMIT for w in late))
    for label, selected in (
            ("late attempt", [w for w in waves if w.first >= LIMIT]),
            ("on-time verification", [w for w in waves if w.elapsed < LIMIT]),
            ("late verification only", [w for w in waves if w.first < LIMIT <= w.elapsed])):
        print(label, len(selected), "overlap ns total median mixed-only-total",
              sum(w.common for w in selected), median(w.common for w in selected),
              sum(w.common - w.exchange - w.wake for w in selected))
    print("case build ns elapsed earliest all-exchange all-wake mixed without-common/exchange/wake")
    for i, w in enumerate(waves):
        first = w.first
        print(i, w.name, "ns", w.elapsed, first, w.exchange, w.wake,
              w.common - w.exchange - w.wake, *w.minima())
