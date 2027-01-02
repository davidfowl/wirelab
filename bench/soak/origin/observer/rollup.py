"""Diagnostic page-table snapshots. Leave the original release counters untouched."""
from time import monotonic_ns


def read(process):
    """Called inside the sampler's existing process and cgroup identity checks."""
    began = monotonic_ns()
    text = (process / "smaps_rollup").read_text()
    ended = monotonic_ns()
    rows = [line.split() for line in text.splitlines() if line.startswith("Rss:")]
    if len(rows) != 1 or len(rows[0]) != 3:
        raise ValueError("expected one Rss reading")
    name, value, unit = rows[0]
    if name != "Rss:" or unit != "kB" or not value.isdecimal():
        raise ValueError("invalid rollup RSS")
    return dict(rss_kib=int(value), began_ns=began, ended_ns=ended)


def measurement(row):
    """Return the sampled RSS, absolute difference from VmRSS and read duration."""
    rollup = row["rollup"]
    rss, begin, end = (rollup[k] for k in ("rss_kib", "began_ns", "ended_ns"))
    if (any(type(n) is not int or n < 0 for n in (rss, begin, end))
            or not row["began_ns"] <= begin <= end <= row["ended_ns"]):
        raise ValueError("invalid rollup in process sample")
    return rss, abs(rss - row["rss_kib"]), end - begin


def summarize(report):
    """Run after the existing replay. These measurements do not score a release."""
    grouped = [[], [], []]
    for point in report["samples"]:
        for index, row in enumerate(point["readings"], point["first"]):
            grouped[index].append(measurement(row))
    result = []
    for rows in grouped:
        rss, differences, duration = zip(*rows, strict=True)
        result.append(dict(count=len(rows), largest_snapshot_kib=max(rss),
                           largest_absolute_difference_kib=max(differences),
                           total_read_ns=sum(duration), slowest_read_ns=max(duration)))
    return result
