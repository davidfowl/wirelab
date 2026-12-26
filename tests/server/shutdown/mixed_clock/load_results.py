"""Check each whole build episode before comparing the two observer configurations."""
import argparse
import json
from pathlib import Path
from statistics import median

from .replay import BODY, check, ordered, require


def common_start(begin, latest, samples):
    # Each rounded elapsed time constrains the same portable stop origin.
    # Allow 0.1 ms display rounding and one ns of float conversion error.
    lo, hi = begin, latest
    for elapsed, first, last in samples:
        ordered(first, last)
        offset = round(elapsed * 1_000_000)
        lo = max(lo, first - offset - 50_001)
        hi = min(hi, last - offset + 50_001)
    require(lo <= hi, "samples have no common stop origin")


def validate(rows, summary):
    n = summary["pairs"]
    require(n > 0 and summary["builds"] == "completed" and summary["ticks"] > 0
            and len(rows) == n * 8, "incomplete build episode")
    previous = {}
    for i, row in enumerate(rows):
        pair = i // 2 + 1
        phase = "before" if pair <= n else "during" if pair <= 3 * n else "after"
        require(row["pair"] == pair and row["phase"] == phase
                and row["traced"] is (i % 2 == pair % 2), "unmatched trial")
        jobs = {"rattle", "blood"} if phase == "during" else set()
        require(row["before"].keys() == row["after"].keys() == jobs, "wrong build conditions")
        for job in jobs:
            start, end = row["before"][job], row["after"][job]
            require(type(start) is int and type(end) is int and previous.get(job, 0) <= start < end,
                    "no measured build progress")
            previous[job] = end
        v = row["verdict"]
        require("error" not in v and v["restart"] is True and 950 <= v["stop_ms"] <= 2000,
                "unsuccessful portable schedule")
        blocked, second, third = v["bodyBytes"]
        late, eof2, eof3 = v["reader_eof_ms"]
        require(0 < blocked < BODY and second == third == BODY
                and 0 < eof2 <= eof3 <= 1000 and late >= v["stop_ms"], "invalid delivery")
        if row["traced"]:
            require(row["hold"] == "none", "injected delay")
            check(row)
            ordered(row["begin"], row["start"], row["lines"][-1][1], row["end"])
        if i:
            ordered(rows[i - 1]["end"], row["begin"])
        require(set(row["client"]) == {"2", "3"}, "unexpected client samples")
        # The portable observer takes a single start sample immediately
        # before signal(). Trace marks that call. Plain has only the first
        # schedstat sample as an upper bound on the start.
        latest = row["start"] if row["traced"] else row["client"]["2"][0][0]
        samples = []
        cpu = queued = 0
        last = row["begin"]
        for peer, elapsed in (("2", eof2), ("3", eof3)):
            a, b = row["client"][peer]
            ordered(last, a[0], b[0], row["end"])
            require(cpu <= a[1] <= b[1] and queued <= a[2] <= b[2], "backwards schedstat counters")
            cpu, queued = b[1:]
            earliest = a[0]
            if row["traced"]:
                read = row["reads"][peer]
                ordered(read["resume"], a[0], read["first"], read["eof"], b[0],
                        row["lines"][int(peer) - 1][1])
                earliest = read["eof"]
            # read_writer samples after EOF, before the closing schedstat.
            samples.append((elapsed, earliest, b[0]))
            last = b[0]
        # The driver samples stop before reading the paused prefix. The
        # restarted server must be ready only after the paused EOF check.
        if row["traced"]:
            paused = row["reads"]["1"]
            samples.append((v["stop_ms"], row["lines"][4][1], paused["resume"]))
            samples.append((late, paused["eof"], row["lines"][5][1]))
        else:
            samples.extend((ms, last, row["end"]) for ms in (v["stop_ms"], late))
        common_start(row["begin"], latest, samples)


def load(path):
    *rows, summary = map(json.loads, Path(path).read_text().splitlines())
    validate(rows, summary)
    return rows


def show(rows):
    print("phase adapter count | reader 3 EOF, host stop, client CPU, client queued (median and range in ms)")
    for phase in ("before", "during", "after"):
        for traced in (False, True):
            metrics = []
            for row in rows:
                if row["phase"] == phase and row["traced"] == traced:
                    v = row["verdict"]
                    cpu, queue = (sum(b[k] - a[k] for a, b in row["client"].values()) / 1e6 for k in (1, 2))
                    metrics.append([v["reader_eof_ms"][2], v["stop_ms"], cpu, queue])
            print(phase, "trace" if traced else "plain", len(metrics),
                  *(f"{median(xs):.1f} ({min(xs):.1f}-{max(xs):.1f})" for xs in zip(*metrics)))


def show_writers(rows):
    print("phase pair adapter writer | client CPU, queued, portable EOF | "
          "trace transport, returning, observed, printing, EOF, report received (ms)")
    for row in rows:
        for writer in (2, 3):
            a, b = row["client"][str(writer)]
            client = [(b[k] - a[k]) / 1e6 for k in (1, 2)]
            client.append(row["verdict"]["reader_eof_ms"][writer - 1])
            stamps = []
            if row["traced"]:
                host = row["writers"][writer - 1]
                stamps = [host[k] for k in ("transport", "returning", "observed", "printing")]
                stamps.append(row["reads"][str(writer)]["eof"])
                stamps.append(row["lines"][writer - 1][1])
            print(row["phase"], row["pair"], "trace" if stamps else "plain", writer,
                  *(f"{ms:.1f}" for ms in client),
                  *(f"{(t - row['start']) / 1e6:.1f}" for t in stamps))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--writers", action="store_true", help="separate each resumed read and write")
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    if args.writers:
        for path in args.paths:
            print(path.name)
            show_writers(load(path))
    else:
        show([row for path in args.paths for row in load(path)])
