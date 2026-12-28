"""Count pending reads at the quiet barriers. Fail the zero-retention check on any stock miss."""
import json
from pathlib import Path
import re
import sys

from .capture import N, digest, run, schedule

HERE = Path(__file__).parent


def require(condition, name):
    if not condition:
        raise ValueError(name)


def read(root):
    return [json.loads(line) for line in (root / "duration.jsonl").read_text().splitlines()]


def check(rows, binaries=None):
    require(N == 1000 and len(rows) == 12, "launch count")
    builds = {}
    for row, case in zip(rows, schedule(), strict=True):
        arm = row["arm"]
        require((arm, row["round"]) == case and type(row["round"]) is int, "launch order")
        require(type(row["checked"]) is int and row["checked"] == 3 * N, "GETs")
        pair = row["library"], row["host"]
        require(pair == builds.setdefault(arm, pair) and
                all(re.fullmatch("[0-9a-f]{64}", value) for value in pair), "inconsistent binaries")
        if binaries:
            require(pair == tuple(digest(binaries / arm / name) for name in ("Http11.dll", "Store.dll")),
                    "binary mismatch")
        require(len(row["phases"]) == 3, "reuse sweeps")
        for phase, data in enumerate(row["phases"]):
            for side in ("before", "after"):
                run.check(data[side], N)
            samples = data["samples"]
            require(len(samples) == 3, "sample count")
            first = samples[0]
            for i, obs in enumerate(samples):
                require(set(obs) == {"readers", "positive", "retained", "advanced", "same", "elapsed_ns"}
                        and all(type(x) is int and x >= 0 for x in obs.values()), "sample fields")
                positive = obs["positive"]
                require(obs["readers"] == N and positive <= N, "reader count")
                if arm == "control":
                    require(positive == N, "control lost a destination")
                if i == 0:
                    require(obs["elapsed_ns"] == obs["retained"] == obs["same"] == 0 and
                            obs["advanced"] == (N if phase else 0), "baseline or reuse")
                else:
                    require(obs["elapsed_ns"] - samples[i-1]["elapsed_ns"] >= i * 10**9, "short pause")
                    # A change makes the pause inconclusive, even at the same count.
                    require(obs["advanced"] == 0 and obs["same"] == N and
                            obs["retained"] == positive == first["positive"], "operation or array changed")
    require(builds["stock"][0] != builds["control"][0], "identical libraries")


def counts(rows, arm):
    return [[p["samples"][0]["positive"] for p in row["phases"]] for row in rows if row["arm"] == arm]


def report(rows, binaries=None):
    check(rows, binaries)
    for arm in ("control", "stock"):
        cases = counts(rows, arm)
        print(arm, "positive per 1,000 peers after each GET sweep", cases)
        print("GETs", len(cases)*3*N, "retained across pause", sum(map(sum, cases)))
    misses = any(any(case) for case in counts(rows, "stock"))
    print("Idle zero-retention target", "FAIL" if misses else "PASS")
    return int(misses)


if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else None
    raise SystemExit(report(read(root or HERE), root))
