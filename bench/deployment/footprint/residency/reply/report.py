"""Replay the two clock bounds and preserve uncertainty about the send return."""
from collections import Counter
from pathlib import Path
from statistics import median
import sys

from .reduce import HERE, PEERS, PERIOD, WAVES, previous, require, state, verdict, verify

ARCHIVE = HERE / "trials.jsonl"
STATES = ("dispatch", "waiting", "sending", "returned", "status", "uncertain")


def check(row):
    previous.configuration(row["config"], row["arm"] == "limit")
    previous.latency_bound(row)
    previous.paced.check(row)
    require(row["warm"] == row["end"] == row["final"] == PEERS and row["empty"] == 0, "client count")
    before, ready, go, done, sample, sampled = row["sample_times"]
    lo, hi = row["origin"]
    require(all(type(x) is int for x in row["origin"] + row["sample_times"])
            and before == 0 < ready <= go < done <= sample < sampled
            and 0 <= lo <= hi <= done - go - row["wall_ns"], "clock bounds")
    early, possible = len(row["reversals"]), row["possible"]
    require(type(possible) is int and 0 <= early <= possible <= row["checked"], "return order")
    require(all(type(row[k]) is int and row[k] > 0 for k in ("cpu_ns", "client_cpu_ns")), "CPU time")
    require(len(row["groups"]) == WAVES, "incomplete trial")
    waves = list(previous.paced.timeline(row))
    # The archive has no peer identifiers. Refuse to count indistinguishable
    # witnesses twice even if two sockets could theoretically tie on all stamps.
    seen_reversals = set()
    for wave, item in row["reversals"]:
        key = (wave, *item)
        require(key not in seen_reversals, "indistinguishable reversal")
        seen_reversals.add(key)
        require(type(wave) is int and 0 <= wave < WAVES and all(type(x) is int for x in item),
                "reversal shape")
        w, s, e, r, f = item
        (_, _, release, finish, _), _ = waves[wave]
        require(release <= w and hi + w <= s <= lo + r and r <= f <= finish
                and e > hi + f, "not a definite reversal")
        require(any(all(a <= x <= b for a, x, b in zip(low, item, high, strict=True))
                    for _, low, high, _ in row["groups"][wave]), "reversal outside bucket")
    for group, (times, _) in zip(row["groups"], waves, strict=True):
        due, _, release, finish, period = times
        end = due + period
        require(period == PERIOD and sum(b[0] for b in group) == PEERS, "wave size")
        seen = set()
        for n, low, high, witness in group:
            require(type(n) is int and n > 0 and len(low) == len(high) == len(witness) == 5
                    and all(type(x) is int for x in low + high + witness), "bucket shape")
            require(all(a <= w <= b for a, w, b in zip(low, witness, high))
                    and (n > 1 or low == high) and witness[-1] == high[-1], "bucket extrema")
            for w, s, e, r, f in (low, high, witness):
                require(release <= w and hi + w <= s <= lo + r and s <= e
                        and r <= f <= finish, "inconsistent exchange")
            bits = verdict(lo, hi, end, witness)
            require(verdict(lo, hi, end, low) == bits == verdict(lo, hi, end, high)
                    and bits not in seen, "mixed or duplicate bucket")
            seen.add(bits)
            yield (lo, hi, end), bits, (n, low, high, witness)
        require(max(b[2][-1] for b in group) == finish, "missing last reply")


def summary(row):
    counts = Counter()
    for _, bits, (n, *_) in check(row):
        first, last = map(state, bits)
        counts[first if first == last else "uncertain"] += n
    return counts


def report(rows):
    previous.paced.verify(rows)
    n = verify((*args, item) for row in rows for args, _, (_, *events) in check(row) for item in events)
    print(n, "bucket extrema and witnesses matched Lean")
    print(sum(r["checked"] + r["warm"] + r["final"] for r in rows), "GETs",
          sum(r["cgroup"]["nr_throttled"] for r in rows), "throttled periods")
    for arm in ("stock", "limit", "both"):
        group = [r for r in rows if arm in (r["arm"], "both")]
        counts = sum((summary(r) for r in group), Counter())
        print(arm, "late", counts.total() - counts["checked"], *(f"{k}={counts[k]}" for k in STATES))
        print("checked before return, certain / possible including certain",
              sum(len(r["reversals"]) for r in group), sum(r["possible"] for r in group))
        if arm != "both":
            print("median server/driver us per GET and scheduled p99 ms",
                  *(round(median(r[k] / r["checked"] / 1000 for r in group), 2)
                    for k in ("cpu_ns", "client_cpu_ns")),
                  round(median(r["scheduled_us"][1] / 1000 for r in group), 2))


if __name__ == "__main__":
    report(previous.read(Path(sys.argv[1]) if len(sys.argv) > 1 else ARCHIVE,
                         Path(sys.argv[2]) if len(sys.argv) > 2 else None))
