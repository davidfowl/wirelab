"""Check the archived Native AOT comparison, or a fresh capture beside its binaries."""
import argparse
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from statistics import median
from unittest.mock import patch

from bench.deployment.footprint.idle.prompt import report as prompt

HERE = Path(__file__).resolve().parent
DIGEST = "b9aeec2936a57aa81c9430983bb71d663346b4f8ba4391a45fbf3f780040ff96"
ARMS = {"direct": "base", "shipping": "lazy", "copy": "base copy", "nginx": "nginx"}


def metrics(row):
    g = row["cycles"][0]
    return {
        "ready MiB": Fraction(row["idle"]["pss"]["Pss"], 1024),
        "end MiB": Fraction(g["end"]["pss"]["Pss"], 1024),
        "quiet MiB": Fraction(g["quiet"]["pss"]["Pss"], 1024),
        "empty MiB": Fraction(g["empty"]["pss"]["Pss"], 1024),
        "paced CPU us": Fraction(g["cpu_ns"], 1000 * prompt.TIMED),
        "whole CPU us": Fraction(g["group_cpu_ns"], 1000 * prompt.ALL),
        "client CPU us": Fraction(g["client_cpu_ns"], 1000 * prompt.TIMED),
        "GET/s": Fraction(10**9 * prompt.TIMED, g["wall_ns"]),
        "release p50 ms": Fraction(str(g["release_us"][0])) / 1000,
        **{f"{name} p99 ms": Fraction(str(g[name + "_us"][1])) / 1000
           for name in ("release", "dispatch", "exchange", "scheduled")},
    }


def summary(rows):
    regular = {(r["batch"], r["server"]): metrics(r) for r in rows if r["server"] in ARMS}
    print("metric |", " | ".join(ARMS.values()), "| paired change % | max base spread %")
    results = {}
    for key in regular[1, "direct"]:
        data = {arm: [regular[n, arm][key] for n in range(1, 7)] for arm in ARMS}
        triples = list(zip(*(data[a] for a in prompt.ARMS), strict=True))
        change = median(prompt.gates.ratio(t) for t in triples) - 1
        spread = max(2 * abs(a - b) / (a + b) for a, _, b in triples)
        print(key, *[f"{float(median(v)):.3f}" for v in data.values()],
              f"{float(100 * change):+.4f}", f"{float(100 * spread):.2f}", sep=" | ")
        if key == "GET/s":
            results[key] = change >= 0
        elif key.startswith(("release ", "exchange ", "scheduled ")):
            results[key] = change <= 0
    return results


def replay(folder=None):
    path = (folder or HERE) / "trials.jsonl"
    if not folder:
        prompt.require(sha256(path.read_bytes()).hexdigest() == DIGEST, "recording changed")
    pins, rows = prompt.turnover.base.read(path)
    if folder:
        prompt.check(pins, rows, folder)
    else:
        # The client and nginx are unchanged. Pin only our C# inputs
        # separately so the prompt study keeps its original identities.
        builds = dict(prompt.ARCHIVE)
        for line in (HERE / "builds.sha256").read_text().splitlines():
            digest, name = line.split()
            prompt.require(name.startswith(("direct/", "copy/", "shipping/")), "unexpected build")
            builds[name] = digest
        with patch.object(prompt, "ARCHIVE", builds):
            prompt.check(pins, rows)
    prompt.turnover.verify(rows)
    prompt.vigil([dict(r["cycles"][0], batch=r["batch"], server=r["server"], senders=r["senders"])
                  for r in rows])
    groups = prompt.compare(rows)
    prompt.gates.verify(groups)
    results = prompt.targets(groups, prompt.reference_wins(rows))
    results.update(summary(rows))
    for mode, records in zip(("paced", "whole"), groups, strict=True):
        print(mode, "total CPU change %", round(float(prompt.aggregate(records) - 1) * 100, 3))
    for row in rows:
        arm = row["server"]
        if arm.endswith("-probe"):
            g = row["cycles"][0]
            allocated = g["end"]["gc"]["allocated"] - g["warm"]["gc"]["allocated"]
            setup = g["warm"]["gc"]["allocated"] - row["idle"]["gc"]["allocated"]
            print(ARMS[arm.removesuffix("-probe")], "probe", row["batch"],
                  "setup B/peer", round(setup / prompt.PEERS, 2), "B/timed GET", round(allocated / prompt.TIMED, 2),
                  "collected bytes open/empty", g["collected"]["gc"]["used"],
                  g["empty_collected"]["gc"]["used"])
    for name, passed in results.items():
        print("PASS" if passed else "MISS", name)
    return all(results.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path)
    parser.add_argument("--require-targets", action="store_true")
    args = parser.parse_args()
    if not replay(args.folder) and args.require_targets:
        raise SystemExit(1)
