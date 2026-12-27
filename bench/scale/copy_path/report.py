"""Replay the pinned comparison and preserve the duplicate controls."""
from collections import Counter
import json
import math
from pathlib import Path
import re
from statistics import median
import subprocess
import tempfile

from .run import COUNT, WARM, NAMES, configuration, plan

HERE = Path(__file__).parent


def read(name):
    return list(map(json.loads, (HERE / name).read_text().splitlines()))


def require(test, why):
    if not test:
        raise ValueError(why)


def configs():
    result = {}
    for name in NAMES:
        with tempfile.TemporaryDirectory() as tmp:
            _, _, result[name] = configuration(Path(tmp), name, Path("nginx"))
    require(result["on"] == result["repeat-on"] != result["off"], "sendfile controls")
    return result


def scheduler(stats):
    def counts(values):
        return all(type(n) is int and n >= 0 for n in values)
    require(type(stats["cpu_ns"]) is int and stats["cpu_ns"] > 0, "process CPU")
    require(counts(stats[k] for k in ("matched", "renamed", "added", "lost")) and
            stats["matched"] > 0, "thread census")
    for group in ("groups_ns", "wait_ns", "slices"):
        require(stats[group].keys() == stats["groups_ns"].keys() and
                counts(stats[group].values()) and 0 < len(stats[group]) <= stats["matched"],
                "thread groups")
    require(type(stats["residual_ns"]) is int and
            sum(stats["groups_ns"].values()) + stats["residual_ns"] == stats["cpu_ns"],
            "thread CPU accounting")


def check(timed, traces):
    expected = configs()
    require(len(traces) == 3, "incomplete traces")
    pins = traces[0]["hashes"]
    require(set(pins) == {"client", "nginx", "Store.dll", "Http11.dll", "Store.runtimeconfig.json"}
            and all(re.fullmatch("[a-f0-9]{64}", v) for v in pins.values()), "invalid identities")
    arguments = []
    series = [(True, traces)]
    if timed is not None:
        series.append((False, timed))
    for trace, rows in series:
        for (trial, label), row in zip(plan(trace), rows, strict=True):
            require(type(row["trial"]) is int and (trial, label) == (row["trial"], row["label"]),
                    "trial order")
            require(row["hashes"] == pins, "binary changed")
            require(row["config"] == expected[label], "configuration changed")
            dotnet = label.endswith("csharp")
            require(type(row["watch"]) is int and (row["watch"] >= 2 if dotnet else row["watch"] == 0),
                    "watch threads")
            n = 200 if trace else COUNT
            require(row["requests"] == n and row["warmup"] == WARM, "wrong request count")
            require(type(row["dials"]) is int and row["dials"] >= 0, "bad redials")
            arguments.append(f"{100 if dotnet else 1000},{n},{row['dials']}")
            if trace:
                require("wall_ns" not in row and "server" not in row, "timed trace")
                calls = row["calls"]
                for total, errors in calls.values():
                    require(type(total) is int and type(errors) is int and 0 <= errors <= total, "call counts")
                path = {"on": "sendfile", "off": "pread64", "csharp": "sendmsg"}[label]
                require(path in calls, "delivery path")
                total, errors = calls[path]
                require(total - errors >= n and (label == "on" or "sendfile" not in calls), "delivery path")
            else:
                require("calls" not in row and type(row["wall_ns"]) is int and row["wall_ns"] > 0,
                        "invalid timed sample")
                require(0 < row["p50_us"] <= row["p99_us"] and math.isfinite(row["p99_us"]), "latency")
                require(len(row["pss_kib"]) >= 2 and
                        all(type(v) is int and v > 0 for v in row["pss_kib"]), "PSS samples")
                scheduler(row["server"])
                scheduler(row["client"])
    decisions = subprocess.check_output(["lean", "-DwarningAsError=true", "--run",
                                         HERE / "Replacement.lean", *arguments], text=True, timeout=60)
    require(decisions.splitlines() == ["true"] * len(arguments), "quota-only redial bounds")


def common(groups):
    for key in ("client", "nginx", "Store.runtimeconfig.json"):
        require(len({r[0]["hashes"][key] for r in groups}) == 1, "comparison inputs changed")


def decisions(x, a, b):
    """Lower or higher than both copies by at least 10% and beyond their spread."""
    low, high = sorted((a, b))
    spread = high - low
    if low - x > spread and 10 * x <= 9 * low:
        return "lower"
    if x - high > spread and 10 * high <= 9 * x:
        return "higher"
    return "unclear"


def comparison(rows):
    for trial in range(1, 6):
        cpu = {r["label"]: r["server"]["cpu_ns"] for r in rows if r["trial"] == trial}
        yield (decisions(cpu["off"], cpu["on"], cpu["repeat-on"]),
               decisions(cpu["off"], cpu["csharp"], cpu["repeat-csharp"]))


def summary(rows):
    print("host server_us client_us wait_us p50_us p99_us rps dials pss_start peak_sample pss_end")
    for label in NAMES:
        group = [r for r in rows if r["label"] == label]

        def mid(key):
            return round(median(key(r) for r in group), 2)

        print(label, mid(lambda r: r["server"]["cpu_ns"] / COUNT / 1000),
              mid(lambda r: r["client"]["cpu_ns"] / COUNT / 1000),
              mid(lambda r: sum(r["client"]["wait_ns"].values()) / COUNT / 1000),
              mid(lambda r: r["p50_us"]), mid(lambda r: r["p99_us"]),
              mid(lambda r: COUNT * 1e9 / r["wall_ns"]), mid(lambda r: r["dials"]),
              mid(lambda r: r["pss_kib"][0]), mid(lambda r: max(r["pss_kib"])),
              mid(lambda r: r["pss_kib"][-1]))
    for control, results in zip(("on", "csharp"), zip(*comparison(rows)), strict=True):
        print("off versus", control, dict(Counter(results)))


if __name__ == "__main__":
    evidence = [read("review.jsonl")]
    check(None, evidence[0])
    for series in ("", "reader/"):
        print(series or "original")
        data = read(series + "trials.jsonl")
        check(data, read(series + "trace.jsonl"))
        evidence.append(data)
        summary(data)
    common(evidence)
