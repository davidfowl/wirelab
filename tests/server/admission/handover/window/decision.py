"""Replay both idle selections and the independent tenth-client deadline."""
from pathlib import Path
import subprocess

from tests.library.idle_slots import LIMIT
from ..clock.replay import check_times, ordered, require


def thresholds(policy, samples):
    if policy != "window":
        return check_times(samples, trial=policy == "long")
    source = Path(__file__).with_name("Window.lean")
    result = subprocess.run(["lean", "-DwarningAsError=true", "--run", str(source),
                             *(str(n) for triple in samples for n in triple)],
                            capture_output=True, text=True, timeout=60)
    require(result.returncode == 0, "invalid window timing: " + result.stderr[:160])
    return list(map(int, result.stdout.splitlines()))


def check(rows):
    require(rows, "missing probe rows")
    decisions = {"current": [], "window": [], "long": []}
    for row in rows:
        try:
            peers, worker = row["idle_ns"], row["retired"]
            require(len(peers) == 7 and all(type(t) is int and t > 0 for t in peers), "idle peer count")
            require(set(worker) == {"idle", "notice", "select", "probe", "retire"} and
                    all(len(pair) == 2 and all(type(n) is int for n in pair) for pair in worker.values()),
                    "malformed retirement trace")
            mine = min(peers)
            require(worker["idle"][0] == worker["idle"][1] == worker["probe"][1] == worker["retire"][1] == mine,
                    "expected the same oldest idle interval")
            # A's slot changed hands once, between its last reply and #9's accept.
            notice, select = worker["notice"], worker["select"]
            require(notice[1] == select[1], "different handover stamps")
            start, end = row["start_ns"], row["received_ns"]
            ordered([max(peers), row["announced_ns"], notice[1], row["accepted_ns"], start,
                     notice[0], select[0], worker["probe"][0], worker["retire"][0], end])
            decisions[row["policy"]].extend((mine, *event) for event in (notice, select))
            seconds = (end - start) / 1_000_000_000
            require(row.get("limit_ms", 1000) == 1000 == LIMIT * 1000 and
                    row["duration_ms"] == seconds * 1000 and row["passed"] is (seconds < LIMIT),
                    "wrong admission duration or verdict")
            if "error" in row:
                require(not row["passed"] and row["error"] == "tenth client missed admission target",
                        "wrong failure reason")
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError("invalid probe row or policy") from error

    for policy, samples in decisions.items():
        if samples:
            for (mine, now, _), limit in zip(samples, thresholds(policy, samples), strict=True):
                require(now - mine >= limit, f"{policy} selected before the applied threshold")
