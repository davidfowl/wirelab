"""Validate the recorded windows first. Infer the late step without the control label."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

HERE = Path(__file__).parent
MS = 1_000_000
BUDGET, GRACE, EARLY, LATE = (n * MS for n in (2400, 1800, 50, 300))
OLD = "old body deadline"
SHARED = "shared grace deadline"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def ordered(*values):
    require(all(type(t) is int and t > 0 for t in values)
            and list(values) == sorted(values), "missing or unordered timestamps")


def sample(origin, offset_ms, lower, upper):
    # The portable verdict rounds a monotonic difference to 0.1 ms.
    # Allow half a digit plus a nanosecond for conversion from float.
    center = origin + round(offset_ms * MS)
    require(max(lower, center - 50_001) <= min(upper, center + 50_001),
            "outside observation bracket")


def crossing(reader, peer, line, upper, grace=None):
    """Which step was already late? Never infer a delayed callback from a late report."""
    cutoff = upper + LATE
    if not reader or not all(reader.get(k) for k in ("observed", "printing", "printed")):
        return "inconclusive"
    if not all(peer.get(k) for k in ("checking", "eof", "returning")):
        return "inconclusive"
    if reader["result"] != "failed" or reader["outcome"] != ("Cancelled" if grace is not None else "BodyTimeout"):
        return "inconclusive"
    ordered(reader["observed"], reader["printing"], line,
            peer["checking"], peer["eof"], peer["returning"])
    if peer["eof"] <= cutoff < peer["returning"]:
        return "observer after EOF"
    if grace is not None:
        if grace > reader["observed"] or reader["callback"]:
            return "inconclusive"
        if cutoff < grace:
            return "late grace callback"
    else:
        fired, delivered = reader["fired"], reader["callback"]
        if not reader["armed"] <= fired <= delivered <= reader["observed"]:
            return "inconclusive"
        if cutoff < fired:
            return "late timer entry"
        if fired <= cutoff < delivered:
            return "late timer delivery"
    if cutoff < reader["observed"]:
        return "late host read observation"
    if cutoff < reader["printing"]:
        return "late report start"
    # A timely print followed by a late observation includes the pipe,
    # the socket, the observer and any work still running in the host.
    return "inconclusive"


def validate(row):
    host = row["host"]
    require(host and host["frequency"] == 1000 * MS, "missing or incompatible server clock")
    ordered(host["arm"], host["armed"], host["callback"])
    a, b, c = host["readers"]
    x, y, z = row["peers"]
    names, stamps = zip(*row["reports"])
    ordered(*stamps)
    if "error" not in row["verdict"]:
        require(names[-2:] == ("ready", "stopped Drained 0"), "missing restart report")
        restart = stamps[-2]
        names, stamps = names[:-2], stamps[:-2]
    require(names[:6] == ("ready", "reading", "reading", "reading", "draining", "failed"),
            "missing first failure")
    require(len(names) == 9 and names[-1] == "stopped TimedOut 0", "missing stop report")
    for i, (reader, peer) in enumerate(zip((a, b, c), (x, y, z)), 1):
        require(reader["id"] == i, "reader identity")
        begin, end = peer["sends"][0]
        ordered(stamps[i - 1], begin, end, stamps[i])
        ordered(begin, reader["start"], reader["arm"], reader["armed"],
                reader["reading"], stamps[i])
        require(reader["due"] == reader["start"] + BUDGET, "body budget changed")
        ordered(reader["reading"], reader["observed"], reader["printing"],
                reader["printed"], stamps[-1])
        if reader["fired"] or reader["callback"]:
            ordered(reader["armed"], reader["fired"], reader["callback"])
        # Listener cleanup can precede the application's cancellation report.
        ordered(reader["reading"], reader["settled"], stamps[-1])
    earliest, latest, younger = row["earliest"], row["latest"], row["younger"]
    stop, draining = row["stop"], row["draining"]
    ordered(earliest - BUDGET, x["sends"][0][0], a["start"], stamps[1], latest - BUDGET,
            latest - BUDGET + 1200 * MS, *x["sends"][1], younger - BUDGET, y["sends"][0][0])
    ordered(stamps[3], stop, host["arm"], host["armed"], stamps[4], draining)
    require(stop < earliest - EARLY and latest + LATE < stop + GRACE - EARLY
            and draining + GRACE + LATE < younger, "insufficient deadline separation")
    require(a["outcome"] == "BodyTimeout" and a["result"] == "failed", "wrong oldest outcome")
    ordered(a["printing"], stamps[5], x["checking"], x["eof"], x["returning"])
    # Before accepting an unnumbered 'failed', exclude either other sender.
    require(stamps[5] < min(b["printing"], c["printing"]), "ambiguous first failure")
    require(earliest - EARLY <= x["returning"], "early first failure")
    error = row["verdict"].get("error")
    old = error and error.startswith(OLD)
    if old:
        # After rejection both younger sockets stay paused. Subsequent
        # lines are diagnostic only. Their order does not identify readers.
        require(names[6:-1] == ("failed", "failed") and len(y["sends"]) == len(z["sends"]) == 1,
                "continued a rejected schedule")
        require(b["result"] == c["result"] == "failed", "unexpected younger success")
    else:
        require(x["returning"] <= latest + LATE, "old observation crossed the cutoff")
        require(names[6:-1] == ("complete 1", "failed") and b["outcome"] == "Completed"
                and b["result"] == "complete 1" and c["result"] == "failed"
                and c["outcome"] == "Cancelled", "younger outcomes")
        ordered(x["returning"], *y["sends"][1], stamps[6], y["checking"], y["eof"],
                y["returning"], *z["sends"][1], stamps[7], z["checking"], z["eof"], z["returning"])
        ordered(b["printing"], stamps[6])
        ordered(c["printing"], stamps[7])
    if not error:
        ordered(z["returning"], stamps[-1])
        sample(stop, row["verdict"]["old_failure_ms"], x["returning"],
               min(latest + LATE, y["sends"][1][0]))
        sample(stop, row["verdict"]["stop_ms"], max(stamps[-1], stop + GRACE - EARLY),
               min(stop + GRACE + 1000 * MS, restart))
        require(row["verdict"]["restart"] and "rejected" not in row, "missing restart")
        ordered(stop + GRACE - EARLY, z["returning"], draining + GRACE + LATE)
        return "pass"
    label, upper, peer = (OLD, latest, x) if old else (SHARED, draining + GRACE, z)
    match = re.fullmatch(label + r" exceeded its observation window by (\d+\.\d) ms", error)
    require(match and "restart" not in row["verdict"], "different portable verdict")
    # The portable sample falls between returning from finish and raising.
    # Its error message rounds the offset from the upper bound to 0.1 ms.
    sample(upper, float(match[1]), max(peer["returning"], upper + LATE + 1), row["rejected"])
    if old:
        return crossing(a, x, stamps[5], upper)
    return "grace / " + crossing(c, z, stamps[7], upper, host["callback"])


def replay(path):
    counts = Counter()
    for i, line in enumerate(path.read_text().splitlines(), 1):
        row = json.loads(line)
        try:
            result = validate(row)
        except (KeyError, ValueError, TypeError, IndexError) as exc:
            raise ValueError(f"{path.name} row {i}: {exc}") from exc
        counts[row["hold"], result] += 1
    require(counts, "empty capture")
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("traces", type=Path, nargs="*", help="instrumented JSONL captures")
    for path in parser.parse_args().traces or (HERE / "pilot.jsonl", HERE / "trials.jsonl"):
        for (hold, result), count in sorted(replay(path).items()):
            print(path.name, hold, result, count)
