"""Replay every scheduled request. Report one summary per fresh server."""
import json
import lzma
from pathlib import Path
from statistics import median
import sys

from .run import COUNT, COUNTERS, LANES, MODES, WINDOWS, order

EXCHANGES = len(WINDOWS) * (COUNT + 2)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def positive(*values):
    return all(type(v) is int and v > 0 for v in values)


def p99(values):
    return sorted(values)[(99 * len(values) - 1) // 100]


def split(stamps, window):
    require(len(stamps) == COUNT, "wrong probe count")
    previous = [0] * LANES
    for i, (sent, verified) in enumerate(stamps):
        due = i * window // COUNT
        eligible = max(previous[i % LANES], due)
        require(type(sent) is int and type(verified) is int
                and eligible <= sent < verified, "out of order on connection")
        previous[i % LANES] = verified
        yield eligible - due, sent - eligible, verified - sent, verified - due


def analyze(batch, ms):
    require(batch.keys() == {"window_ms", "armed_ns", "notice_ns", "release_ns", "stamps"},
            "wrong batch fields")
    require(batch["window_ms"] == ms and positive(batch["window_ms"], batch["armed_ns"],
                                                batch["notice_ns"], batch["release_ns"]),
            "invalid batch clocks")
    window = ms * 1_000_000
    release = batch["release_ns"]
    require(release >= window, "early release")
    stamps = batch["stamps"]
    parts = list(split(stamps, window))
    sent, verified = zip(*stamps)
    # Each miss belongs to exactly one stage at the deadline.
    # A request can only start once its own connection is free.
    eligible = LANES + sum(t <= window for t in verified[:-LANES])
    started = sum(t <= window for t in sent)
    timely = sum(t <= window for t in verified)
    return dict(window_ms=ms, started=started, queued=COUNT - eligible, unsent=eligible - started,
                pending=started - timely, over100=sum(t > 100_000_000 for *_, t in parts),
                timely=timely,
                sent_before=sum(t < release for t in sent),
                verified_before=sum(t < release for t in verified),
                recovery=max(0, max(verified) - release),
                late_release=release - window,
                blocked=sum(q > 0 for q, *_ in parts),
                backlog=p99([q for q, *_ in parts]),
                dispatch=p99([d for _, d, _, _ in parts]),
                response=p99([r for _, _, r, _ in parts]),
                total=p99([t for *_, t in parts]))


def read(stream):
    result = []
    for line, key in zip(stream, order(), strict=True):
        row = json.loads(line)
        require(row.keys() == {"round", "mode", "elapsed_ns", "batches", *COUNTERS}
                and (row["round"], row["mode"]) == key, "trial order or schema")
        require(positive(row["round"], row["elapsed_ns"], *(row[k] for k in COUNTERS)),
                "invalid counters")
        require(max(row["rss_start"], row["rss_end"]) <= row["rss_peak"], "invalid peak")
        batches = row["batches"]
        summaries = [analyze(b, ms) for b, ms in zip(batches, WINDOWS, strict=True)]
        minimum = sum(b["armed_ns"] + b["notice_ns"] + 25_000_000
                      + max(b["release_ns"], max(t for _, t in b["stamps"])) for b in batches)
        require(minimum <= row["elapsed_ns"], "impossible trial duration")
        row["batches"] = summaries
        result.append(row)
    return result


def show(rows):
    print("mode round CPU_us/exch allocated_B/exch RSS_start_MiB RSS_end_MiB peak_MiB pool elapsed_s")
    for row in rows:
        print(row["mode"], row["round"], round(row["cpu_ns"] / EXCHANGES / 1000, 2),
              round(row["allocated"] / EXCHANGES, 2),
              *(round(row[k] / 2**20, 2) for k in ("rss_start", "rss_end", "rss_peak")),
              row["workers"], round(row["elapsed_ns"] / 1e9, 3))
    print("short_counts_whole_launch_costs mode scheduled timely queued unsent pending over100ms empty_batches",
          "median_CPU_us/exch median_alloc_B/exch median_RSS_start_MiB median_RSS_end_MiB")
    for mode in MODES:
        trials = [r for r in rows if r["mode"] == mode]
        short = [b for r in trials for b in r["batches"] if b["window_ms"] == 500]
        print("500ms", mode, len(short) * COUNT,
              *(sum(b[k] for b in short) for k in ("timely", "queued", "unsent", "pending", "over100")),
              sum(not b["timely"] for b in short),
              *(round(median(r[k] for r in trials) / divisor, 2) for k, divisor in
                (("cpu_ns", EXCHANGES * 1000), ("allocated", EXCHANGES),
                 ("rss_start", 2**20), ("rss_end", 2**20))))
    for label, selection in (("first", slice(1)), ("repeat", slice(1, 4)), ("long", slice(4, 5))):
        print(label, "mode sent verified sent_before verified_before blocked",
              "p99_ms(backlog dispatch response total) max_recovery_ms max_release_lag_ms")
        for mode in MODES:
            groups = [r["batches"][selection] for r in rows if r["mode"] == mode]
            flat = [b for group in groups for b in group]
            counts = [sum(b[k] for b in flat) for k in
                      ("started", "timely", "sent_before", "verified_before", "blocked")]
            # Equal weight per process, then median across the four processes.
            tails = [median(median(b[k] for b in group) for group in groups) for k in
                     ("backlog", "dispatch", "response", "total")]
            peaks = [max(b[k] for b in flat) for k in ("recovery", "late_release")]
            print(label, mode, *counts, *(round(n / 1e6, 3) for n in tails + peaks))


if __name__ == "__main__":
    path = Path(sys.argv[1])
    with (lzma.open if path.suffix == ".xz" else open)(path, "rt") as stream:
        show(read(stream))
