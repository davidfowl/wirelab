"""Bound the two outer legs of the same slow streaming GETs, window by window."""
from argparse import ArgumentParser
import json
import lzma
from pathlib import Path
from statistics import median

from bench.csharp.idle_buffers.input.adaptive.latency.report import Turn, percentile
from .capture import MEASURE, PEERS, WARM, WINDOWS, order


def split(peers, counts=(WARM, *([MEASURE] * WINDOWS), PEERS)):
    if len(peers) != counts[-1]:
        raise ValueError("wrong socket count")
    windows = [[] for _ in counts]
    width = None
    minimum = None
    for group in peers:
        last = -1
        for stamps in group:
            if len(stamps) != 7 or any(type(t) is not int or t < 0 for t in stamps):
                raise ValueError("invalid durations")
            phase, setup, exchange, head, reply, write, gap = stamps
            if not last <= phase <= last + 1 or phase >= len(counts) or last == len(counts) - 1:
                raise ValueError("missing, unordered or repeated final phase")
            last = phase
            outside = exchange - head - reply
            if exchange == 0 or outside < gap:
                raise ValueError("no common clock offset")
            minimum = gap if minimum is None else min(minimum, gap)
            width = outside - gap if width is None else min(width, outside - gap)
            windows[phase].append(Turn(setup + exchange, setup, exchange, head, reply,
                                       head + reply, outside, write, gap))
        if last != len(counts) - 1:
            raise ValueError("incomplete socket lifetime")
    if minimum != 0 or tuple(map(len, windows)) != counts:
        raise ValueError("gap normalization or phase counts")
    return windows[1:-1], width


def tail(turns, width):
    if not turns or len(turns) % 100:
        raise ValueError("need whole percentiles")
    # Keep socket and ordinal order as the tie breaker. Do not select
    # separate tails for the legs or subtract unrelated percentiles.
    ordered = sorted(turns, key=lambda row: -row.elapsed)
    slow = ordered[:len(turns) // 100]
    total = sum(t.elapsed for t in slow)
    lower = sum(t.gap for t in slow)
    upper = sum(t.outside - t.gap for t in slow)
    span = len(slow) * width
    scale = 100 / total
    return dict(p99=percentile([t.elapsed for t in turns], 99) / 1000,
                mean=total / len(slow) / 1000, width=width / 1000,
                setup=sum(t.setup for t in slow) * scale,
                before_lo=lower * scale, before_hi=(lower + span) * scale,
                read_handler=sum(t.head for t in slow) * scale,
                handler_body=sum(t.reply for t in slow) * scale,
                after_lo=(upper - span) * scale, after_hi=upper * scale,
                before_majority=sum(2 * t.gap > t.elapsed for t in slow),
                after_majority=sum(2 * (t.outside - t.gap - width) > t.elapsed for t in slow),
                overlap=sum(t.write > t.outside - t.gap for t in turns),
                possible=sum(t.write > t.outside - t.gap - width for t in turns))


def replay(lines):
    data = {}
    for key, line in zip(order(), lines, strict=True):
        number, senders, peers = json.loads(line)
        if type(number) is not int or type(senders) is not int or key != (number, senders):
            raise ValueError("unexpected launch order")
        windows, width = split(peers)
        for index, turns in enumerate(windows, 1):
            data[number, senders, index] = tail(turns, width)
    return data


def report(data):
    print("Medians across launches. Times in µs, shares in %, last four columns are counts.")
    print("senders window", *next(iter(data.values())))
    for senders in (1, 4):
        for i in range(1, WINDOWS + 1):
            sample = [d for (_, s, w), d in data.items() if s == senders and w == i]
            print(senders, i, *(f"{median(row[k] for row in sample):.2f}" for k in sample[0]))
        rows = [d for (_, s, _), d in data.items() if s == senders]
        for leg in ("before", "after"):
            shares = [d[leg + "_lo"] for d in rows]
            print(senders, leg, "minimum lower share", round(min(shares), 2),
                  "windows above half", sum(x > 50 for x in shares),
                  "individual majorities", sum(d[leg + "_majority"] for d in rows))
    print("Max uncertainty µs", max(d["width"] for d in data.values()))
    print("Producer completion after verification, definite to possible",
          *(sum(d[k] for d in data.values()) for k in ("overlap", "possible")))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=Path(__file__).with_name("turns.jsonl.xz"))
    with lzma.open(parser.parse_args().path, "rt") as lines:
        report(replay(lines))
