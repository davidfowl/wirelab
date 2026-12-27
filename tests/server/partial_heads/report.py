"""Replay observations and compare each alternative to both stock launches."""
import argparse
from math import isfinite
from pathlib import Path
import re
from statistics import median

from ..slow_replies.dispatch.report import read, require
from .build import SIZE_POLICIES
from .observe import BOUNDARIES, CASES
from .run import COUNT, PAUSE, PEERS, PIECES, PIN, POLICIES, SAMPLES, schedule


TIMED = ("fragments", "prompt", "fragments-apart", "prompt-apart")


def archive(root=None, size=False):
    directory = Path(__file__).parent
    if size:
        directory /= "size"

    def capture(name):
        return read(root / (name + ".jsonl") if root else directory / (name + ".jsonl.gz"))

    series = {name: capture(name) for name in ("observe", *TIMED)}
    if size:
        series["classes"] = capture("classes")
        series["rounded"] = {name: capture("rounded/" + name) for name in TIMED}
    return series


# Blood 0.0.19 byte buffers on this build. For a fresh allocation the
# visible capacity can be smaller than the usable backing class.
CLASSES = (64, 96, 128, 192, 256, 384, 512, 768, 1024, 1536, 2048, 3072, 4096)


def backing(cap):
    return next((k for k in CLASSES if cap <= k), cap) if cap else 0


def reserve(cap, needed):
    target = cap or max(64, needed)
    while target < needed:
        target *= 2
    return target


def growth(cap, needed):
    target = reserve(cap, needed)
    available = backing(cap)
    return target if target <= available else max(target, 2 * available)


def ask(n, cap, policy):
    if policy == "copy" or n == 0:
        return 8192
    return min(8192, cap - n if cap > n else cap)


def check_reads(policy, event, prior_cap):
    old, n, source = event[:3]
    calls, total, initial, room, first, last_cap, last = event[10:]
    require(old <= initial <= n and initial <= room and n <= last_cap, "receive range")
    if old:
        require((initial, room) == (old, prior_cap), "resumed buffer")
    require(first == ask(initial, room, policy) and last == ask(n, last_cap, policy), "receive size")
    # One final would-block probe. Every previous read advanced at least one byte.
    require(1 <= calls <= n - initial + 1 and (calls == 1) == (n == initial), "receive count")
    if calls == 1:
        require(first == last == total, "single probe")
    else:
        middle = total - first - last
        require(calls - 2 <= middle <= 8192 * (calls - 2) and
                n - initial <= total - last, "offered space")
    # Only two-call visits reveal the result of the first reservation.
    if calls == 2:
        require(growth(room, initial + first) == last_cap, "growth on read")
    require(growth(last_cap, n + last) == source, "growth on probe")


def check_cuts(row, pieces, size):
    policy = row["policy"]
    previous = until = prior_cap = 0
    require(len(row["events"]) == len(pieces), "missing suspension")
    for part, event in zip(pieces, row["events"], strict=True):
        require(all(type(n) is int and n >= 0 for n in event), "native observation")
        require(len(event) == (17 if size else 10), "trace schema")
        old, n, source, cap, copied, heap, calls, _, before, after = event[:10]
        require(old == previous and n == old + len(part) and n <= source, "prefix length")
        transfer = policy == "move" or (policy == "bounded" and source <= max(64, 2*n))
        compact = max(64, n)
        if policy == "rounded":
            transfer = source <= max(64, 2*n) and source.bit_count() == 1
            compact = 1 << (compact - 1).bit_length()
        require((cap, copied) == ((source, 0) if transfer else (compact, n)), "handoff")
        require((heap > 0) == (calls > 0), "allocation")
        # The first pipeline visit finishes an earlier GET before the
        # deadline for this head is established. Subsequent visits start
        # after the listener credits its worker delay.
        require(0 < before <= after and before >= until, "clock order")
        if old or row["case"] != "pipeline":
            require(before == after, "deadline changed during visit")
        if size:
            check_reads(policy, event, prior_cap)
            if old and policy == "rounded":
                require(copied == 0, "second compaction")
        previous, until, prior_cap = n, after, cap
    require(row["checked_bytes"] == previous, "checked length")


def check(series, size=False):
    policies = SIZE_POLICIES if size else POLICIES
    builds = {}

    def identity(row, key, field="binary"):
        value = row[field]
        require(row["pin"] == PIN, "environment")
        require(re.fullmatch("[0-9a-f]{64}", value) and builds.setdefault(key, value) == value,
                "binary identity")

    def verify(rows, arms, cases):
        expected = [(p, c) for p in arms for c in cases]
        require([(r["policy"], r["case"]) for r in rows] == expected, "trace cases")
        for r in rows:
            identity(r, ("trace", r["policy"]))
            require(r["cpus"] == [0, 1], "trace placement")
            check_cuts(r, cases[r["case"]], size)

    verify(series["observe"], policies, CASES)
    end = check_timing(series, policies, identity)
    if size:
        verify(series["classes"], ("bounded", "rounded"), BOUNDARIES)
        check_timing(series["rounded"], ("copy", "rounded", "bounded"), identity, end)
    require(len(set(builds.values())) == (9 if size else 7), "distinct builds")


def check_timing(series, policies, identity, prior=0):
    for name in TIMED:
        case, _, apart = name.partition("-")
        rows = series[name]
        require([(r["round"], r["arm"]) for r in rows] == list(schedule((*policies, "repeat"))), "order")
        for r in rows:
            identity(r, "copy" if r["arm"] == "repeat" else r["arm"])
            require(prior < r["begin"] < r["finish"] and r["case"] == case, "launch")
            placement = (r["cpus"], r.get("server_cpus"))
            require(placement == (([0], [1]) if apart else ([0, 1], None)), "placement")
            prior = r["finish"]
            if case == "prompt":
                identity(r, "client", "load")
                require(r["requests"] == COUNT and 0 <= r["dials"] <= COUNT, "GET count")
                require(0 < r["p50_us"] <= r["p99_us"] and isfinite(r["p99_us"]) and
                        min(r["cpu_ns"], r["wall_ns"], r["end_kib"]) > 0, "cost")
            else:
                require(r["peers"] == PEERS and r["bytes"] == sum(map(len, PIECES)) and
                        r["replies"] == 2*PEERS + len(PIECES), "paired replies")
                require(len(r["periods"]) == len(PIECES) and len(r["pss_kib"]) == len(SAMPLES)+2
                        and min(r["pss_kib"]) > 0 and 0 < r["partial_ns"] <= r["cpu_ns"], "samples")
                for send, probe, pause in r["periods"]:
                    require(send > 0 and 0 < probe < 10**9 and pause >= PAUSE*10**9, "probe")
    return prior


def metrics(row):
    if row["case"] == "prompt":
        return dict(cpu_us=row["cpu_ns"]/COUNT/1000, p99_us=row["p99_us"],
                    rate=COUNT*1e9/row["wall_ns"], pss=row["end_kib"])
    _, first, small, large, final = row["pss_kib"]
    return dict(cpu_us=row["cpu_ns"]/row["replies"]/1000, partial_ms=row["partial_ns"]/1e6,
                first=first, small=small, large=large, final=final,
                fanout_ms=sum(p[0] for p in row["periods"])/1e6,
                probe_ms=max(p[1] for p in row["periods"])/1e6)


def report(series, size=False):
    check(series, size)
    alternative = "spare" if size else "move"
    for row in series["observe"]:
        events = row["events"]
        print(row["policy"], row["case"], "last cap", events[-1][3], "copied, heap, calls, copies",
              *[sum(e[i] for e in events) for i in range(4, 8)])
        if size:
            print("  receive calls, space requested", sum(e[10] for e in events), sum(e[11] for e in events))
    timing_report(series, alternative)
    if size:
        for row in series["classes"]:
            events = row["events"]
            print(row["policy"], row["case"], "handoffs copied, bytes, heap",
                  sum(e[4] > 0 for e in events), sum(e[4] for e in events), sum(e[5] for e in events))
        for name in ("observe", "classes"):
            rows = series[name]
            for policy in sorted({r["policy"] for r in rows}):
                events = [e for r in rows if r["policy"] == policy for e in r["events"]]
                print(name, policy, "suspensions, copies, bytes, heap, allocations, receives",
                      len(events), sum(e[4] > 0 for e in events),
                      *(sum(e[i] for e in events) for i in (4, 5, 6, 10)))
        pairs = [e for r in series["observe"] for e in r["events"] if e[10] == 2]
        print("reserve target differs from visible capacity",
              sum(reserve(e[13], e[12] + e[14]) != e[15] for e in pairs), "of", len(pairs))
        arms = [[e[3] for r in series["classes"] if r["policy"] == policy for e in r["events"]]
                for policy in ("bounded", "rounded")]
        print("larger parked capacity with rounding", sum(a < b for a, b in zip(*arms, strict=True)))
        timing_report(series["rounded"], "rounded")


def timing_report(series, alternative):
    for case in TIMED:
        groups = {a: [metrics(r) for r in series[case] if r["arm"] == a] for a in ("copy", "repeat", alternative, "bounded")}
        for a in groups:
            rows = groups[a]
            print(case, a, {k: round(median(v[k] for v in rows), 3) for k in rows[0]})
            if a in (alternative, "bounded"):
                pairs = list(zip(rows, groups["copy"], groups["repeat"], strict=True))
                print("  lower/higher than both", {k: (sum(x[k] < min(y[k], z[k]) for x, y, z in pairs),
                                                       sum(x[k] > max(y[k], z[k]) for x, y, z in pairs))
                                                 for k in rows[0]})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, nargs="?")
    parser.add_argument("--size", action="store_true")
    args = parser.parse_args()
    report(archive(args.root, args.size), args.size)
